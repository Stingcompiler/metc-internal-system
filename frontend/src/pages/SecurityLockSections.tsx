import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { PasswordField } from "../ui/PasswordField";
import { SelectField } from "../ui/SelectField";

type PinState = Schemas["PinState"];
type Device = Schemas["TrustedDevice"];
type Policy = Schemas["SessionPolicy"];

const SECTION = "grid gap-4 card wide:[--card-p:1.5rem]";
const HEADING = "m-0 text-lg font-bold text-heading";

function fieldError(failure: ApiError | null, name: string): string | undefined {
  return failure?.fieldErrors[name]?.[0];
}

/** The employee's own PIN: chosen, changed or removed with the account password. */
export function PinSection() {
  const queryClient = useQueryClient();
  const state = useQuery({ queryKey: ["pin"], queryFn: () => api<PinState>("/auth/pin/") });
  const [editing, setEditing] = useState(false);
  const [length, setLength] = useState(6);
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState<{ pin?: boolean; password?: boolean }>({});
  const [done, setDone] = useState<"saved" | "removed" | null>(null);

  const save = useMutation({
    mutationFn: () =>
      api<PinState>("/auth/pin/", { method: "PUT", body: { password, pin } }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["pin"], saved);
      setEditing(false);
      setPin("");
      setPassword("");
      setDone("saved");
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      api<PinState>("/auth/pin/remove/", { method: "POST", body: { password } }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["pin"], saved);
      setEditing(false);
      setPassword("");
      setDone("removed");
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const blanks = { pin: pin.length !== length, password: !password };
    setMissing(blanks);
    if (blanks.pin || blanks.password) {
      return;
    }
    setDone(null);
    save.mutate();
  }

  const failure =
    save.error instanceof ApiError ? save.error : remove.error instanceof ApiError ? remove.error : null;
  const current = state.data;

  return (
    <section aria-labelledby="pin-title" className={SECTION}>
      <h2 id="pin-title" className={HEADING}>
        {t("pin.title")}
      </h2>
      <p className="m-0 text-base text-muted">{t("pin.intro")}</p>
      {done && <Alert tone="success">{t(done === "saved" ? "pin.saved" : "pin.removed")}</Alert>}
      {current && (
        <>
          <p className="m-0 text-base">
            {current.is_set
              ? t("pin.isSet").replace("{length}", String(current.length))
              : t("pin.notSet")}
          </p>
          <p className="m-0 text-sm text-muted">
            {current.this_device_trusted ? t("pin.thisDeviceTrusted") : t("pin.thisDeviceNotTrusted")}
          </p>
        </>
      )}
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      {!editing ? (
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={() => {
              setEditing(true);
              setDone(null);
            }}
          >
            {current?.is_set ? t("pin.change") : t("pin.save")}
          </Button>
        </div>
      ) : (
        <form onSubmit={submit} noValidate className="grid gap-4">
          <SelectField
            id="pin-length"
            label={t("pin.length")}
            value={String(length)}
            onChange={(event) => {
              setLength(Number(event.target.value));
              setPin("");
            }}
          >
            <option value="6">{t("pin.six")}</option>
            <option value="8">{t("pin.eight")}</option>
          </SelectField>
          <Field
            id="pin-new"
            label={t("pin.new")}
            hint={t("pin.newHint")}
            dir="ltr"
            type="password"
            inputMode="numeric"
            autoComplete="off"
            maxLength={length}
            value={pin}
            onChange={(event) => setPin(event.target.value.replace(/\D/g, ""))}
            error={
              missing.pin
                ? t("pin.wrongLength").replace("{length}", String(length))
                : fieldError(failure, "pin")
            }
          />
          <PasswordField
            id="pin-password"
            label={t("pin.password")}
            hint={t("pin.passwordHint")}
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={missing.password ? t("field.required") : fieldError(failure, "password")}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={save.isPending}>
              {t("pin.save")}
            </Button>
            {current?.is_set && (
              <Button
                variant="secondary"
                busy={remove.isPending}
                onClick={() => {
                  if (!password) {
                    setMissing({ password: true });
                    return;
                  }
                  setDone(null);
                  remove.mutate();
                }}
              >
                {t("pin.remove")}
              </Button>
            )}
            <Button variant="secondary" onClick={() => setEditing(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

/** The devices the employee trusted at sign-in, any of which they can stop trusting. */
export function DevicesSection() {
  const queryClient = useQueryClient();
  const devices = useQuery({
    queryKey: ["devices"],
    queryFn: () => api<Device[]>("/auth/devices/"),
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api<Device>(`/auth/devices/${id}/revoke/`, { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["devices"] });
      void queryClient.invalidateQueries({ queryKey: ["pin"] });
    },
  });

  return (
    <section aria-labelledby="devices-title" className={SECTION}>
      <h2 id="devices-title" className={HEADING}>
        {t("devices.title")}
      </h2>
      <p className="m-0 text-base text-muted">{t("devices.intro")}</p>
      {revoke.error instanceof ApiError && <Alert tone="danger">{revoke.error.message}</Alert>}
      {devices.data && devices.data.length === 0 && (
        <p className="m-0 text-base">{t("devices.none")}</p>
      )}
      {devices.data && devices.data.length > 0 && (
        <ul className="m-0 grid list-none gap-3 p-0">
          {devices.data.map((device) => (
            <li
              key={device.id}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 first:border-t-0 first:pt-0"
            >
              <div className="grid min-w-0 gap-1">
                <p className="m-0 font-semibold">
                  {device.label}
                  {device.current && (
                    <span className="ms-2 text-sm font-normal text-muted">
                      ({t("devices.current")})
                    </span>
                  )}
                </p>
                <p className="m-0 text-sm text-muted">
                  {device.revoked_at
                    ? `${t("devices.revoked")}: ${formatDateTime(device.revoked_at)}`
                    : `${t("devices.lastUsed")}: ${formatDateTime(device.last_used_at)}`}
                </p>
              </div>
              {!device.revoked_at && (
                <Button
                  variant="secondary"
                  busy={revoke.isPending && revoke.variables === device.id}
                  onClick={() => revoke.mutate(device.id)}
                >
                  {t("devices.revoke")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The college's idle lock and session length, for the system admin. */
export function PolicySection() {
  const queryClient = useQueryClient();
  const policy = useQuery({
    queryKey: ["session-policy"],
    queryFn: () => api<Policy>("/identity/session-policy/"),
  });
  const [idle, setIdle] = useState<string | null>(null);
  const [hours, setHours] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      api<Policy>("/identity/session-policy/", {
        method: "PUT",
        body: {
          idle_lock_minutes: Number(idle ?? policy.data?.idle_lock_minutes),
          session_hours: Number(hours ?? policy.data?.session_hours),
        },
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["session-policy"], saved);
      setIdle(null);
      setHours(null);
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;
  if (!policy.data) {
    return null;
  }

  return (
    <section aria-labelledby="policy-title" className={SECTION}>
      <h2 id="policy-title" className={HEADING}>
        {t("policy.title")}
      </h2>
      <p className="m-0 text-base text-muted">{t("policy.intro")}</p>
      {save.isSuccess && <Alert tone="success">{t("policy.saved")}</Alert>}
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <form
        noValidate
        className="grid gap-4 tablet:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <Field
          id="policy-idle"
          label={t("policy.idle")}
          hint={t("policy.idleHint")}
          dir="ltr"
          inputMode="numeric"
          value={idle ?? String(policy.data.idle_lock_minutes)}
          onChange={(event) => setIdle(event.target.value.replace(/\D/g, ""))}
          error={fieldError(failure, "idle_lock_minutes")}
        />
        <Field
          id="policy-hours"
          label={t("policy.hours")}
          hint={t("policy.hoursHint")}
          dir="ltr"
          inputMode="numeric"
          value={hours ?? String(policy.data.session_hours)}
          onChange={(event) => setHours(event.target.value.replace(/\D/g, ""))}
          error={fieldError(failure, "session_hours")}
        />
        <Button type="submit" busy={save.isPending} className="justify-self-start tablet:col-span-2">
          {t("policy.save")}
        </Button>
      </form>
    </section>
  );
}
