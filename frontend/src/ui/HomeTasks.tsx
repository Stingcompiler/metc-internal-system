import {
  Award,
  Banknote,
  ClipboardCheck,
  FilePenLine,
  HandCoins,
  KeyRound,
  ReceiptText,
  School,
  Search,
  Stamp,
  UserCog,
  UserPlus,
  Vault,
  type LucideIcon,
} from "lucide-react";

import { t, type MessageKey } from "../i18n";
import { usePermissions, type Permission } from "../session/useMe";
import { Tile, Tiles } from "./Tiles";

interface Task {
  to: string;
  label: MessageKey;
  icon: LucideIcon;
  /** All of these, the page's own guard among them. What it allows is still checked by the server. */
  needs: Permission[];
}

// The day's work of each office, most frequent first. Each leads to the page that does it.
const TASKS: Task[] = [
  { to: "/students/new", label: "task.admit", icon: UserPlus, needs: ["students.write"] },
  { to: "/students", label: "task.findStudent", icon: Search, needs: ["students.read"] },
  { to: "/certificates/new", label: "task.certificate", icon: Award, needs: ["students.write"] },
  {
    to: "/permits",
    label: "task.collect",
    icon: HandCoins,
    needs: ["payments.collect", "students.read"],
  },
  {
    to: "/receipts/paper/new",
    label: "task.paperReceipt",
    icon: ReceiptText,
    needs: ["payments.collect"],
  },
  { to: "/treasury", label: "task.treasury", icon: Vault, needs: ["treasury.keep"] },
  {
    to: "/expenses/requests/new",
    label: "task.spend",
    icon: Banknote,
    needs: ["expenses.spend"],
  },
  {
    to: "/expenses/requests",
    label: "task.approveSpending",
    icon: ClipboardCheck,
    needs: ["expenses.approve", "expenses.spend"],
  },
  {
    to: "/expenses/requests",
    label: "task.deanDecides",
    icon: ClipboardCheck,
    needs: ["expenses.decide"],
  },
  {
    to: "/receipts/prior",
    label: "task.priorPayments",
    icon: Stamp,
    needs: ["payments.prior"],
  },
  {
    to: "/receipts/paper",
    label: "task.paperCredit",
    icon: Stamp,
    needs: ["payments.paper_credit"],
  },
  {
    to: "/certificates",
    label: "task.decideCertificates",
    icon: FilePenLine,
    needs: ["certificates.decide"],
  },
  { to: "/grants", label: "task.decideGrants", icon: KeyRound, needs: ["grants.decide"] },
  { to: "/accounts/new", label: "task.newAccount", icon: UserCog, needs: ["accounts.manage"] },
  { to: "/college", label: "task.years", icon: School, needs: ["college.manage"] },
];

/**
 * What the signed-in employee comes to do, first on the home page: one tile per task their
 * permissions allow, each leading to the page that does it. Nothing while the permissions
 * are on their way, and no heading for someone with no task.
 */
export function HomeTasks() {
  const { ready, can } = usePermissions();
  const mine = ready ? TASKS.filter((task) => task.needs.every(can)) : [];
  if (mine.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby="home-tasks" className="col-span-full grid gap-3">
      <h2 id="home-tasks" className="m-0 text-lg font-bold text-heading">
        {t("home.tasks")}
      </h2>
      <Tiles>
        {mine.map((task) => (
          <Tile key={task.label} to={task.to} icon={task.icon}>
            {t(task.label)}
          </Tile>
        ))}
      </Tiles>
    </section>
  );
}
