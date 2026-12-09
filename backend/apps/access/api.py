"""HTTP for roles, assignments and the departments a user may see.

Views translate a request into one command and its result into JSON. They hold
no rules: permission and state checks live in services and policy.
"""

from typing import Any

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access import policy, services
from apps.access.models import DiscountDelegation, Role, RoleAssignment, RoleGrantRequest
from apps.college.models import Department
from apps.identity import mfa
from apps.identity.api import AccountSerializer, UserBriefSerializer, current_user
from apps.identity.models import User
from apps.kernel.api import ErrorSerializer, PercentField
from apps.kernel.errors import NotAllowed

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class DepartmentSerializer(serializers.ModelSerializer[Department]):
    class Meta:
        model = Department
        fields = ("id", "code", "name")


class HeldRoleSerializer(serializers.ModelSerializer[RoleAssignment]):
    role_label = serializers.CharField(source="get_role_display", read_only=True)
    department = DepartmentSerializer(read_only=True, allow_null=True)

    class Meta:
        model = RoleAssignment
        fields = ("role", "role_label", "department", "ends_at")


class MeSerializer(serializers.Serializer[Any]):
    user = AccountSerializer()
    roles = HeldRoleSerializer(many=True)
    permissions = serializers.ListField(
        child=serializers.CharField(),
        help_text="ما تعرضه الواجهة لهذا المستخدم. الخادم يفحص كل أمر على أي حال.",
    )
    mfa_enabled = serializers.BooleanField()
    mfa_required = serializers.BooleanField(
        help_text="صحيح إذا كان للمستخدم دور يتطلب المصادقة الثنائية."
    )


class RoleCatalogueSerializer(serializers.Serializer[Any]):
    role = serializers.ChoiceField(choices=Role.choices)
    role_label = serializers.CharField()
    department_scoped = serializers.BooleanField()
    single_holder = serializers.BooleanField()
    can_request = serializers.BooleanField()
    can_decide = serializers.BooleanField()
    can_revoke = serializers.BooleanField()
    can_grant_directly = serializers.BooleanField(
        help_text="يمنحه مدير النظام مباشرة دون اعتماد، ما دام المنح المباشر مفعّلاً."
    )


class AssignmentSerializer(serializers.ModelSerializer[RoleAssignment]):
    user = UserBriefSerializer(read_only=True)
    role_label = serializers.CharField(source="get_role_display", read_only=True)
    department = DepartmentSerializer(read_only=True, allow_null=True)
    revoked_by = UserBriefSerializer(read_only=True, allow_null=True)
    granted_by = UserBriefSerializer(read_only=True, allow_null=True)
    is_open = serializers.SerializerMethodField()

    class Meta:
        model = RoleAssignment
        fields = (
            "id",
            "user",
            "role",
            "role_label",
            "department",
            "starts_at",
            "ends_at",
            "granted_by",
            "grant_reason",
            "is_open",
            "revoked_at",
            "revoked_by",
            "revoke_reason",
        )

    @extend_schema_field(serializers.BooleanField())
    def get_is_open(self, assignment: RoleAssignment) -> bool:
        return assignment.revoked_at is None


class GrantRequestSerializer(serializers.ModelSerializer[RoleGrantRequest]):
    target_user = UserBriefSerializer(read_only=True)
    requested_by = UserBriefSerializer(read_only=True)
    decided_by = UserBriefSerializer(read_only=True, allow_null=True)
    department = DepartmentSerializer(read_only=True, allow_null=True)
    role_label = serializers.CharField(source="get_role_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = RoleGrantRequest
        fields = (
            "id",
            "target_user",
            "role",
            "role_label",
            "department",
            "ends_at",
            "reason",
            "requested_by",
            "requested_at",
            "status",
            "status_label",
            "decided_by",
            "decided_at",
            "decision_note",
        )


class GrantRequestCreateSerializer(serializers.Serializer[Any]):
    target_user_id = serializers.IntegerField()
    role = serializers.ChoiceField(choices=Role.choices)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=300)


class RejectSerializer(serializers.Serializer[Any]):
    note = serializers.CharField(max_length=300)


class RevokeSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)


class MeView(APIView):
    # A privileged user without a second factor must still learn that they need one.
    mfa_exempt = True

    @extend_schema(operation_id="auth_me", responses={200: MeSerializer, 401: ErrorSerializer})
    def get(self, request: Request) -> Response:
        user = current_user(request)
        roles = (
            RoleAssignment.objects.active()
            .filter(user=user)
            .select_related("department")
            .order_by("role", "department__code")
        )
        return Response(
            MeSerializer(
                {
                    "user": user,
                    "roles": roles,
                    "permissions": policy.permissions_for(user),
                    "mfa_enabled": mfa.is_enabled(user),
                    "mfa_required": policy.mfa_required(user),
                }
            ).data
        )


class RoleCatalogueView(APIView):
    @extend_schema(
        operation_id="roles_list",
        responses={200: RoleCatalogueSerializer(many=True), 401: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        return Response(policy.role_catalogue(current_user(request)))


class DepartmentListView(generics.ListAPIView[Department]):
    """Departments inside the caller's scope. Others are not listed at all."""

    serializer_class = DepartmentSerializer
    pagination_class = None

    def get_queryset(self) -> QuerySet[Department]:
        return policy.departments_for(current_user(self.request))

    @extend_schema(
        operation_id="departments_list", responses={200: DepartmentSerializer(many=True)}
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class DepartmentDetailView(generics.RetrieveAPIView[Department]):
    """A department outside the caller's scope answers 404, as if it did not exist."""

    serializer_class = DepartmentSerializer

    def get_queryset(self) -> QuerySet[Department]:
        return policy.departments_for(current_user(self.request))

    @extend_schema(
        operation_id="departments_retrieve",
        responses={200: DepartmentSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AssignmentListView(generics.ListAPIView[RoleAssignment]):
    serializer_class = AssignmentSerializer

    def get_queryset(self) -> QuerySet[RoleAssignment]:
        assignments = policy.assignments_for(current_user(self.request))
        if self.request.query_params.get("open") == "true":
            assignments = assignments.filter(revoked_at__isnull=True)
        holder = self.request.query_params.get("user")
        if holder and holder.isdecimal():
            assignments = assignments.filter(user_id=int(holder))
        return assignments

    @extend_schema(
        operation_id="assignments_list",
        parameters=[
            OpenApiParameter("open", bool, description="التكليفات غير المنتهية فقط"),
            OpenApiParameter("user", int, description="تكليفات موظف بعينه"),
        ],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AssignmentRevokeView(APIView):
    @extend_schema(
        operation_id="assignments_revoke",
        request=RevokeSerializer,
        responses={200: AssignmentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RevokeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = services.revoke_assignment(
            actor=current_user(request),
            assignment_id=pk,
            reason=serializer.validated_data["reason"],
        )
        return Response(AssignmentSerializer(assignment).data)


class GrantRequestListCreateView(generics.ListAPIView[RoleGrantRequest]):
    serializer_class = GrantRequestSerializer

    def get_queryset(self) -> QuerySet[RoleGrantRequest]:
        requests = policy.grant_requests_for(current_user(self.request))
        wanted = self.request.query_params.get("status")
        return requests.filter(status=wanted) if wanted else requests

    @extend_schema(
        operation_id="grant_requests_list",
        parameters=[
            OpenApiParameter("status", str, enum=RoleGrantRequest.Status.values, required=False)
        ],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="grant_requests_create",
        request=GrantRequestCreateSerializer,
        responses={201: GrantRequestSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = GrantRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        department_id = data.get("department_id")
        grant = services.request_grant(
            actor=current_user(request),
            target_user=get_object_or_404(User, pk=data["target_user_id"]),
            role=data["role"],
            department=(get_object_or_404(Department, pk=department_id) if department_id else None),
            ends_at=data.get("ends_at"),
            reason=data["reason"],
        )
        return Response(GrantRequestSerializer(grant).data, status=status.HTTP_201_CREATED)


class DirectGrantView(APIView):
    """A role granted at once by the system administrator, while direct grants are on."""

    @extend_schema(
        operation_id="direct_grants_create",
        request=GrantRequestCreateSerializer,
        responses={201: AssignmentSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = GrantRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        department_id = data.get("department_id")
        assignment = services.grant_directly(
            actor=current_user(request),
            target_user=get_object_or_404(User, pk=data["target_user_id"]),
            role=data["role"],
            department=(get_object_or_404(Department, pk=department_id) if department_id else None),
            ends_at=data.get("ends_at"),
            reason=data["reason"],
        )
        return Response(AssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)


class GrantRequestApproveView(APIView):
    @extend_schema(
        operation_id="grant_requests_approve",
        request=None,
        responses={200: AssignmentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        assignment = services.approve_grant(actor=current_user(request), request_id=pk)
        return Response(AssignmentSerializer(assignment).data)


class GrantRequestRejectView(APIView):
    @extend_schema(
        operation_id="grant_requests_reject",
        request=RejectSerializer,
        responses={200: GrantRequestSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = services.reject_grant(
            actor=current_user(request), request_id=pk, note=serializer.validated_data["note"]
        )
        return Response(GrantRequestSerializer(grant).data)


class GrantRequestCancelView(APIView):
    @extend_schema(
        operation_id="grant_requests_cancel",
        request=None,
        responses={200: GrantRequestSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        grant = services.cancel_grant(actor=current_user(request), request_id=pk)
        return Response(GrantRequestSerializer(grant).data)


# Discount delegations.


class DelegationSerializer(serializers.ModelSerializer[DiscountDelegation]):
    registrar = UserBriefSerializer(read_only=True)
    granted_by = UserBriefSerializer(read_only=True)
    revoked_by = UserBriefSerializer(read_only=True, allow_null=True)
    max_percent = PercentField(read_only=True)
    in_force = serializers.SerializerMethodField(
        help_text="غير مسحوب، واليوم داخل مدته.",
    )

    class Meta:
        model = DiscountDelegation
        fields = (
            "id",
            "registrar",
            "max_percent",
            "valid_from",
            "valid_to",
            "reference",
            "granted_by",
            "granted_at",
            "in_force",
            "revoked_at",
            "revoked_by",
            "revoke_reason",
        )

    @extend_schema_field(serializers.BooleanField())
    def get_in_force(self, delegation: DiscountDelegation) -> bool:
        today = timezone.localdate()
        return (
            delegation.revoked_at is None and delegation.valid_from <= today <= delegation.valid_to
        )


class DelegationCreateSerializer(serializers.Serializer[Any]):
    registrar_id = serializers.IntegerField(min_value=1)
    max_percent = PercentField(help_text="أعلى نسبة يخفّضها المسجل من دراسة فصل.")
    valid_from = serializers.DateField()
    valid_to = serializers.DateField(help_text="آخر يوم يُمنح فيه تخفيض بهذا التفويض.")
    reference = serializers.CharField(max_length=200, help_text="مرجع قرار الشؤون العلمية.")


class DelegationListCreateView(generics.ListAPIView[DiscountDelegation]):
    """Academic affairs and the chief registrar see every delegation; a registrar sees own."""

    serializer_class = DelegationSerializer

    def get_queryset(self) -> QuerySet[DiscountDelegation]:
        delegations = policy.delegations_for(current_user(self.request))
        registrar = self.request.query_params.get("registrar", "")
        if registrar.isascii() and registrar.isdigit():
            delegations = delegations.filter(registrar_id=int(registrar))
        if self.request.query_params.get("in_force") == "true":
            delegations = delegations.in_force()
        return delegations

    @extend_schema(
        operation_id="discount_delegations_list",
        parameters=[
            OpenApiParameter("registrar", int, description="تفويضات مسجل بعينه"),
            OpenApiParameter("in_force", bool, description="النافذة اليوم فقط"),
        ],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="discount_delegations_create",
        request=DelegationCreateSerializer,
        responses={201: DelegationSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = DelegationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delegation = services.grant_discount_delegation(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(DelegationSerializer(delegation).data, status=status.HTTP_201_CREATED)


class DelegableRegistrarSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    full_name = serializers.CharField()
    departments = serializers.ListField(
        child=serializers.CharField(), help_text="أقسام كتابته، وفارغة لمن يكتب في كل الأقسام."
    )


class DelegableRegistrarsView(APIView):
    """Whom academic affairs may delegate discounts to: those who write student files."""

    @extend_schema(
        operation_id="discount_delegations_registrars",
        responses={200: DelegableRegistrarSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        if not policy.can_delegate_discounts(user):
            raise NotAllowed(
                "ROLE_REQUIRED",
                "تفويض التخفيض تمنحه الشؤون العلمية.",
                required_roles=list(policy.DELEGATES_DISCOUNTS),
            )
        rows = [
            {"id": person.pk, "full_name": person.full_name, "departments": departments}
            for person, departments in policy.delegable_registrars(user)
        ]
        return Response(DelegableRegistrarSerializer(rows, many=True).data)


class DelegationRevokeView(APIView):
    @extend_schema(
        operation_id="discount_delegations_revoke",
        request=RevokeSerializer,
        responses={200: DelegationSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RevokeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delegation = services.revoke_discount_delegation(
            actor=current_user(request),
            delegation_id=pk,
            reason=serializer.validated_data["reason"],
        )
        return Response(DelegationSerializer(delegation).data)
