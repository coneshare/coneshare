import { Suspense, useEffect } from "react";
import { Outlet, useLocation } from "react-router-dom";
import Header from "./Header";
import Sidebar from "./Sidebar";
import { BreadcrumbProvider } from "./BreadcrumbProvider";
import { SidebarProvider, useSidebar } from "./SidebarProvider";
import { cn } from "../../lib/utils";
import { UserProvider } from "../../contexts/UserProvider";
import { UploadProgressIndicator } from "../documents/UploadProgressIndicator";
import { useLanguageSync } from "../../hooks/useLanguageSync";
import { GlobalErrorBoundary } from "../common/GlobalErrorBoundary";
import { SuspenseProgressFallback } from "../common/TopProgressBar";

function Layout() {
  useLanguageSync();
  const { isCollapsed, closeMobileSidebar } = useSidebar();
  const location = useLocation();

  useEffect(() => {
    closeMobileSidebar();
  }, [location.pathname, closeMobileSidebar]);

  return (
    <div
      className={cn(
        "grid h-screen w-full grid-rows-[minmax(0,1fr)] overflow-hidden transition-all",
        isCollapsed
          ? "md:grid-cols-[4rem_1fr]"
          : "md:grid-cols-[16rem_1fr]"
      )}
    >
      <Sidebar />
      <div className="grid grid-rows-[auto_1fr] overflow-hidden">
        <Header />
        <main className="relative overflow-auto p-4 md:p-6">
          <GlobalErrorBoundary inline key={location.pathname}>
            <Suspense fallback={<SuspenseProgressFallback />}>
              <Outlet />
            </Suspense>
          </GlobalErrorBoundary>
        </main>
      </div>
      <UploadProgressIndicator />
    </div>
  );
}

function MainLayout() {
  return (
    <SidebarProvider>
      <UserProvider>
        <BreadcrumbProvider>
          <Layout />
        </BreadcrumbProvider>
      </UserProvider>
    </SidebarProvider>
  );
}

export default MainLayout;
