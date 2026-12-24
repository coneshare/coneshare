import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { WHATS_NEW } from "../../lib/constants";

const SidebarContext = createContext();

function readWhatsNewDismissed() {
  try {
    return window.localStorage.getItem(WHATS_NEW.storageKey) === "1";
  } catch {
    return false;
  }
}

export function SidebarProvider({ children }) {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [isWhatsNewDismissed, setIsWhatsNewDismissed] = useState(readWhatsNewDismissed);
  const mobileTriggerRef = useRef(null);

  const toggleSidebar = useCallback(() => {
    setIsCollapsed((prev) => !prev);
  }, []);

  const openMobileSidebar = useCallback(() => {
    setIsMobileOpen(true);
  }, []);

  const closeMobileSidebar = useCallback(() => {
    setIsMobileOpen(false);
  }, []);

  const toggleMobileSidebar = useCallback(() => {
    setIsMobileOpen((prev) => !prev);
  }, []);

  const dismissWhatsNew = useCallback(() => {
    try {
      window.localStorage.setItem(WHATS_NEW.storageKey, "1");
    } catch {
      // Ignore storage errors in restricted browsing contexts
    }
    setIsWhatsNewDismissed(true);
  }, []);

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === "]") {
        event.preventDefault();
        toggleSidebar();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [toggleSidebar]);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return undefined;
    }

    const mediaQuery = window.matchMedia("(min-width: 768px)");
    const handleChange = (event) => {
      if (event.matches) {
        setIsMobileOpen(false);
      }
    };

    if (typeof mediaQuery.addEventListener === "function") {
      mediaQuery.addEventListener("change", handleChange);
      return () => mediaQuery.removeEventListener("change", handleChange);
    }

    if (typeof mediaQuery.addListener === "function") {
      mediaQuery.addListener(handleChange);
      return () => mediaQuery.removeListener(handleChange);
    }

    return undefined;
  }, []);

  return (
    <SidebarContext.Provider
      value={{
        isCollapsed,
        toggleSidebar,
        isMobileOpen,
        setIsMobileOpen,
        openMobileSidebar,
        closeMobileSidebar,
        toggleMobileSidebar,
        mobileTriggerRef,
        isWhatsNewDismissed,
        dismissWhatsNew,
      }}
    >
      {children}
    </SidebarContext.Provider>
  );
}

export function useSidebar() {
  const context = useContext(SidebarContext);
  if (context === undefined) {
    throw new Error("useSidebar must be used within a SidebarProvider");
  }
  return context;
}
