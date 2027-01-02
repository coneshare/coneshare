import * as React from "react"
import * as TabsPrimitive from "@radix-ui/react-tabs"

import { cn } from "../../lib/utils"

const TabsVariantContext = React.createContext("underline")

const Tabs = React.forwardRef(({ variant = "underline", ...props }, ref) => (
  <TabsVariantContext.Provider value={variant}>
    <TabsPrimitive.Root ref={ref} {...props} />
  </TabsVariantContext.Provider>
))
Tabs.displayName = TabsPrimitive.Root.displayName

const TabsList = React.forwardRef(({ className, variant: variantProp, ...props }, ref) => {
  const contextVariant = React.useContext(TabsVariantContext)
  const variant = variantProp || contextVariant

  return (
    <TabsPrimitive.List
      ref={ref}
      className={cn(
        variant === "underline"
          ? "tabs-underline-list flex w-full items-center gap-6 overflow-x-auto border-b border-border text-muted-foreground"
          : "inline-flex h-10 items-center justify-center rounded-lg border border-border/60 bg-muted p-1 text-muted-foreground",
        className
      )}
      {...props}
    />
  )
})
TabsList.displayName = TabsPrimitive.List.displayName

const TabsTrigger = React.forwardRef(({ className, variant: variantProp, onClick, ...props }, ref) => {
  const contextVariant = React.useContext(TabsVariantContext)
  const variant = variantProp || contextVariant

  const handleClick = (event) => {
    if (variant === "underline" && typeof event.currentTarget?.scrollIntoView === "function") {
      event.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" })
    }
    onClick?.(event)
  }

  return (
    <TabsPrimitive.Trigger
      ref={ref}
      onClick={handleClick}
      className={cn(
        variant === "underline"
          ? "tabs-underline-trigger inline-flex shrink-0 items-center justify-center whitespace-nowrap rounded-sm px-1 pb-2.5 pt-1 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset disabled:pointer-events-none disabled:opacity-50 aria-selected:text-foreground"
          : "inline-flex items-center justify-center whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium ring-offset-background transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 aria-selected:bg-background aria-selected:text-foreground aria-selected:shadow-xs aria-selected:ring-1 aria-selected:ring-border/60",
        className
      )}
      {...props}
    />
  )
})
TabsTrigger.displayName = TabsPrimitive.Trigger.displayName

const TabsContent = React.forwardRef(({ className, ...props }, ref) => (
  <TabsPrimitive.Content
    ref={ref}
    className={cn(
      "mt-4 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:ring-offset-2",
      className
    )}
    {...props}
  />
))
TabsContent.displayName = TabsPrimitive.Content.displayName

export { Tabs, TabsList, TabsTrigger, TabsContent }
