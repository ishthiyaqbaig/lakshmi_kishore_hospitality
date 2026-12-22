import { FinanceAccountingWorkspace } from "./FinanceAccountingWorkspace";

type Permission = {
  module_code: string;
  resource_code: string;
  action: string;
};

export function FinanceJournalPanel({
  permissions,
}: {
  permissions: readonly Permission[];
}) {
  return <FinanceAccountingWorkspace permissions={permissions} />;
}
