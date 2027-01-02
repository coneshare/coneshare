import * as React from "react";

import { cn } from "../../lib/utils";

const Select = React.forwardRef(({ className, ...props }, ref) => {
  return (
    <select
      className={cn(
        "ui-select block h-10 w-full cursor-pointer rounded-md border border-input bg-background ps-3 pe-9 py-2 text-sm text-foreground shadow-sm ring-offset-background transition-colors enabled:hover:border-slate-300 dark:enabled:hover:border-slate-700 placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50",
        className
      )}
      ref={ref}
      {...props}
    />
  );
});
Select.displayName = "Select";

export { Select };
