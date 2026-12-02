import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { usePromotionPreview, useYears } from "../api/college";
import type { Promotion, PromotionRow } from "../api/college";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Latin } from "../ui/Facts";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** One student of the list: who they are, and the semester they move from and to. */
function Student({ row, why }: { row: PromotionRow; why?: boolean }) {
  return (
    <li className="grid gap-1 border-t border-line pt-2">
      <span>
        {row.student.name_ar} · <Latin>{row.student.system_no}</Latin> · {row.department} ·{" "}
        {row.program}
      </span>
      <span className="text-sm text-muted">
        {t("promotion.semester")} <Latin>{row.from_semester}</Latin>
        {!why && (
          <>
            {" "}
            {t("promotion.to")} <Latin>{row.to_semester}</Latin>
          </>
        )}
      </span>
      {why && <span className="text-sm text-ink">{row.reason}</span>}
    </li>
  );
}

function Rows({
  id,
  title,
  rows,
  why = false,
}: {
  id: string;
  title: string;
  rows: PromotionRow[];
  why?: boolean;
}) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {title}: <Latin>{rows.length}</Latin>
      </h2>
      {rows.length > 0 && (
        <ul aria-labelledby={id} className="m-0 grid list-none gap-2 p-0">
          {rows.map((row) => (
            <Student key={row.enrollment_id} row={row} why={why} />
          ))}
        </ul>
      )}
    </section>
  );
}

export function YearPromotionPage() {
  const id = Number(useParams().id);
  const queryClient = useQueryClient();
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const preview = usePromotionPreview(id);
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState<Promotion | null>(null);
  const promote = useMutation({
    mutationFn: () => api<Promotion>(`/college/years/${id}/promotion/`, { method: "POST" }),
    onSuccess: async (result) => {
      setDone(result);
      setConfirming(false);
      await queryClient.invalidateQueries({ queryKey: ["years", id, "promotion"] });
    },
  });
  const failure = promote.error instanceof ApiError ? promote.error : null;
  const shown = done ?? preview.data;

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("promotion.title")}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      <p className="m-0 text-base text-muted">{t("promotion.intro")}</p>

      {preview.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {preview.error && !done && <Alert tone="danger">{preview.error.message}</Alert>}
      {done && <Alert tone="success">{t("promotion.done")}</Alert>}

      {shown && (
        <>
          <Rows
            id="promotion-moves"
            title={t(done ? "promotion.moved" : "promotion.moves")}
            rows={shown.moves}
          />
          <Rows id="promotion-excluded" title={t("promotion.excluded")} rows={shown.excluded} why />
          <p className="m-0 text-base text-muted">
            {t("promotion.already")}: <Latin>{shown.already}</Latin>
          </p>
          {!done && shown.moves.length === 0 && (
            <Alert tone="neutral">{t("promotion.nothing")}</Alert>
          )}
          {!done && shown.moves.length > 0 && (
            <div>
              <Button onClick={() => setConfirming(true)}>{t("promotion.submit")}</Button>
            </div>
          )}
        </>
      )}

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("promotion.submit")}
        description={t("promotion.confirm")}
        confirmLabel={t("promotion.submit")}
        busy={promote.isPending}
        error={failure?.message}
        onConfirm={() => promote.mutate()}
      />

      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
