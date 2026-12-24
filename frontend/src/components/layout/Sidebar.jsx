import { useTranslation } from "react-i18next";
import { cn } from "../../lib/utils";
import { Sheet, SheetContent, SheetTitle } from "../ui/Sheet";
import SidebarContent from "./SidebarContent";
import SidebarFooter from "./SidebarFooter";
import SidebarHeader from "./SidebarHeader";
import { useSidebar } from "./SidebarProvider";

function Sidebar() {
  const { t } = useTranslation();
  const { isCollapsed, isMobileOpen, setIsMobileOpen, mobileTriggerRef } = useSidebar();

  return (
    <>
      <aside
        data-collapsed={isCollapsed}
        className={cn(
          "hidden min-h-0 flex-col overflow-y-auto border-r bg-gray-100/40 transition-all dark:bg-gray-800/40 md:flex data-[collapsed=true]:w-16 data-[collapsed=false]:w-64"
        )}
      >
        <SidebarHeader />
        <SidebarContent />
        <SidebarFooter />
      </aside>

      <Sheet open={Boolean(isMobileOpen)} onOpenChange={setIsMobileOpen}>
        <SheetContent
          id="mobile-sidebar"
          side="left"
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            mobileTriggerRef?.current?.focus();
          }}
          className="flex w-64 max-w-[85vw] flex-col p-0 md:hidden"
        >
          <SheetTitle className="sr-only">{t('nav.navigationMenu')}</SheetTitle>
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-gray-100/40 dark:bg-gray-800/40">
            <SidebarHeader isMobile />
            <SidebarContent isMobile />
            <SidebarFooter isMobile />
          </div>
        </SheetContent>
      </Sheet>
    </>
  );
}

export default Sidebar;
