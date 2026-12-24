import { ChevronsUpDown, CircleUserRound, KeyRound, LogOut, Shield, Cloud, Lock, Sparkles } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Avatar, AvatarFallback, AvatarImage } from "../ui/Avatar";
import { Button } from "../ui/Button";
import { Skeleton } from "../ui/Skeleton";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../ui/DropdownMenu";
import { useSidebar } from "./SidebarProvider";
import { cn } from "../../lib/utils";
import { useUser } from "../../contexts/UserProvider";
import { getAvatarInitial } from "../../utils/formatters";

function NavUser({ isMobile = false } = {}) {
  const { t } = useTranslation();
  const { isCollapsed, closeMobileSidebar } = useSidebar();
  const navigate = useNavigate();
  const { user, handleLogout } = useUser();
  const collapsed = isMobile ? false : isCollapsed;

  const handleNavigate = (path) => {
    if (isMobile) {
      closeMobileSidebar?.();
    }
    navigate(path);
  };

  const handleUserLogout = () => {
    if (isMobile) {
      closeMobileSidebar?.();
    }
    handleLogout();
  };

  if (!user) {
    return (
      <div
        className={cn(
          "flex items-center gap-2 rounded-lg",
          collapsed ? "h-10 w-10 justify-center p-0" : "px-3 py-2"
        )}
      >
        <Skeleton className="h-8 w-8 rounded-full shrink-0" />
        <div className={cn("grid flex-1 gap-1.5", collapsed && "hidden")}>
          <Skeleton className="h-3.5 w-24" />
          <Skeleton className="h-2.5 w-32" />
        </div>
      </div>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className={cn(
            "w-full justify-start gap-2",
            collapsed ? "h-10 w-10 justify-center p-0" : "px-3"
          )}
        >
          <Avatar className="h-8 w-8">
            <AvatarImage src={user.avatar_url || ""} alt={user.name || ""} />
            <AvatarFallback>{getAvatarInitial(user.name, user.email)}</AvatarFallback>
          </Avatar>
          <div
            className={cn("grid flex-1 text-left", collapsed && "hidden")}
          >
            <span className="truncate text-sm font-semibold">{user.name || user.email}</span>
            <span className="truncate text-xs text-gray-500">
              {user.email}
            </span>
          </div>
          <ChevronsUpDown
            className={cn("ml-auto h-4 w-4", collapsed && "hidden")}
          />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-56" align="end" forceMount>
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => handleNavigate("/settings")}>
            <CircleUserRound className="mr-2 h-4 w-4" />
            <span>{t('settings.profile')}</span>
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => handleNavigate("/settings/password")}>
            <Lock className="mr-2 h-4 w-4" />
            <span>{t('settings.changePassword')}</span>
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => handleNavigate("/settings/integrations")}>
            <Cloud className="mr-2 h-4 w-4" />
            <span>{t('settings.cloudStorage')}</span>
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => handleNavigate("/settings/api-keys")}>
            <Sparkles className="mr-2 h-4 w-4" />
            <span>{t('settings.mcpAndKeys')}</span>
          </DropdownMenuItem>
        </DropdownMenuGroup>
        {user?.role == 'admin' && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => handleNavigate("/admin/settings")}>
              <Shield className="mr-2 h-4 w-4" />
              <span>{t('settings.adminPanel')}</span>
            </DropdownMenuItem>
          </>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={handleUserLogout}>
          <LogOut className="mr-2 h-4 w-4" />
          <span>{t('auth.logout')}</span>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export default NavUser;
