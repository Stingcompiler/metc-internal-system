import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { useStudent } from "../api/students";
import type { Student } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";

interface StudentFormPageProps {
  title: string;
  intro?: string;
  /** The form, drawn once the file is read, so it opens with what the file holds. */
  children: (student: Student) => ReactNode;
}

/** The frame of a form that changes one student's file: whose file it is, and the way back. */
export function StudentFormPage({ title, intro, children }: StudentFormPageProps) {
  const id = Number(useParams().id);
  const file = useStudent(id);
  const missing = file.error instanceof ApiError && file.error.status === 404;

  return (
    <>
      <div className="grid gap-1">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{title}</h1>
        {file.data && (
          <p className="m-0 text-base text-muted">
            {file.data.name_ar} · <Latin>{file.data.system_no}</Latin>
          </p>
        )}
      </div>
      {intro && <p className="m-0 text-base text-muted">{intro}</p>}
      {file.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {file.error && (
        <Alert tone="danger">{missing ? t("student.notFound") : file.error.message}</Alert>
      )}
      {file.data && children(file.data)}
      <Link to={missing ? "/students" : `/students/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
