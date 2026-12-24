import { ChevronsLeft, ChevronsRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useSidebar } from "./SidebarProvider";
import { cn } from "../../lib/utils";
import { Button } from "../ui/Button";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "../ui/Tooltip";

import { useBranding } from "../../contexts/BrandingProvider";

function SidebarHeader({ isMobile = false } = {}) {
  const { t } = useTranslation();
  const { isCollapsed, toggleSidebar, closeMobileSidebar } = useSidebar();
  const { brandName, brandLogoUrl, brandWebsiteUrl } = useBranding();
  const collapsed = isMobile ? false : isCollapsed;

  const logoContent = (
    <>
      <img src={brandLogoUrl} alt={`${brandName} logo`} className="h-6 w-6 shrink-0 object-contain" />
      <span className={cn("truncate", collapsed && "hidden")}>{brandName}</span>
    </>
  );

  return (
    <div className={cn("flex h-14 shrink-0 items-center border-b px-4", isMobile && "pr-12")}>
      {brandWebsiteUrl ? (
        <a
          href={brandWebsiteUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="flex min-w-0 flex-1 items-center gap-2 font-semibold"
          aria-label={`${brandName} Home`}
        >
          {logoContent}
        </a>
      ) : (
        <Link
          to="/"
          onClick={() => isMobile && closeMobileSidebar?.()}
          className="flex min-w-0 flex-1 items-center gap-2 font-semibold"
          aria-label={`${brandName} Home`}
        >
          {logoContent}
        </Link>
      )}
      {!isMobile && (
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                onClick={toggleSidebar}
                className="h-8 w-8"
              >
                {collapsed ? (
                  <ChevronsRight className="h-5 w-5" />
                ) : (
                  <ChevronsLeft className="h-5 w-5" />
                )}
                <span className="sr-only">{t('nav.toggleSidebar')}</span>
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right">
              <p>{t('nav.pressToToggleSidebar')}</p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      )}
    </div>
  );
}
export default SidebarHeader;
