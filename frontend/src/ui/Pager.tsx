import { formatCount } from "../design/format";
import { t } from "../i18n";
import { Button } from "./Button";

interface PagerProps {
  page: number;
  pages: number;
  onPage: (page: number) => void;
}

/** Previous and next under a list. Absent when one page holds every row. */
export function Pager({ page, pages, onPage }: PagerProps) {
  if (pages <= 1) {
    return null;
  }
  return (
    <nav aria-label={t("pager.label")} className="flex items-center justify-between gap-2">
      <Button variant="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        {t("pager.previous")}
      </Button>
      <p className="m-0 text-sm text-muted" role="status">
        {t("pager.page")} {formatCount(page)} {t("pager.of")} {formatCount(pages)}
      </p>
      <Button variant="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        {t("pager.next")}
      </Button>
    </nav>
  );
}
