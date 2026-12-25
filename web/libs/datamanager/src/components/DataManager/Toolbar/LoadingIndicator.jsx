import { inject } from "mobx-react";
import { Skeleton } from "@humansignal/ui";

const injector = inject(({ store }) => {
  const { dataStore, currentView } = store;

  return {
    loading: dataStore?.loading || currentView?.locked,
  };
});

export const LoadingIndicator = injector(({ loading }) => {
  if (!loading) return null;
  return <Skeleton className="h-4 w-16 rounded-smaller" role="status" aria-label="Loading" />;
});
