import { forwardRef, useId, type ButtonHTMLAttributes, type MouseEvent } from "react";
import { LoaderCircle, type LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import { Tooltip } from "./Tooltip";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Leading lucide icon. */
  icon?: LucideIcon;
  loading?: boolean;
  /**
   * Why the action is unavailable, e.g. "Close needs a recorded verification".
   * Disables the button but keeps it focusable so the reason can be read.
   */
  disabledReason?: string;
  /**
   * What the button does, shown on hover and focus, e.g. "Merges the revert PR and syncs the controller".
   * Use it wherever the label alone does not say what will happen. A disabledReason takes its place.
   */
  hint?: string;
}

const base =
  "inline-flex items-center justify-center whitespace-nowrap rounded-sm border font-semibold select-none " +
  "transition-[background-color,border-color,color,box-shadow,transform] duration-150 ease-out";

// sm 36px · md 44px (the comfortable click target) · lg 48px for the one main action of a page.
const sizes: Record<ButtonSize, string> = {
  sm: "h-9 gap-1.5 px-3.5 text-sm",
  md: "h-11 gap-2 px-5 text-base",
  lg: "h-12 gap-2 px-6 text-base",
};

const iconSizes: Record<ButtonSize, number> = { sm: 16, md: 18, lg: 18 };

// Every button has a fill and an edge at rest, so it reads as pressable before the pointer reaches it.
// Hover deepens the fill and lifts the button 1px with a soft shadow; pressing sets it back down, darker.
const lift = "hover:-translate-y-px hover:shadow-raised active:translate-y-0 active:shadow-none";

const variants: Record<ButtonVariant, { idle: string; hover: string }> = {
  // The one step the page is for: solid tea green.
  primary: {
    idle: "border-accent-hover bg-accent text-on-accent shadow-control",
    hover: cx("hover:bg-accent-hover active:bg-nav-surface", lift),
  },
  // Every other action: tonal, a green tint with a green edge.
  secondary: {
    idle: "border-accent-border bg-accent-soft text-accent-hover shadow-control",
    hover: cx("hover:border-accent hover:bg-accent-soft-hover active:bg-accent-border", lift),
  },
  // Destructive or stopping: solid red.
  danger: {
    idle: "border-sev1-hover bg-sev1 text-on-accent shadow-control",
    hover: cx("hover:bg-sev1-hover active:border-sev1-hover active:bg-sev1-hover", lift),
  },
  // Low-emphasis, repeated in a list (Mark read, Expand): a neutral tint that turns green under the pointer.
  ghost: {
    idle: "border-border bg-surface-2 text-text-2",
    hover: "hover:border-accent-border hover:bg-accent-soft hover:text-accent-hover active:bg-accent-soft-hover",
  },
};

// A blocked button keeps its shape but loses its colour, so it never looks like a faded live one.
const blockedClass = "cursor-not-allowed border-border bg-surface-3 text-text-3 shadow-none";

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", icon: Icon, loading, disabledReason, hint, disabled, className, children, onClick, type = "button", ...rest },
  ref,
) {
  const reasonId = useId();
  const blocked = Boolean(disabled || disabledReason);
  const inactive = blocked || Boolean(loading);
  const iconSize = iconSizes[size];
  const tip = disabledReason ?? hint;

  const handleClick = (e: MouseEvent<HTMLButtonElement>) => {
    if (inactive) {
      e.preventDefault();
      return;
    }
    onClick?.(e);
  };

  const button = (
    <button
      ref={ref}
      type={type}
      // A disabledReason keeps the button focusable (aria-disabled) so keyboard users can reach the reason.
      disabled={disabled && !disabledReason}
      aria-disabled={inactive || undefined}
      aria-busy={loading || undefined}
      aria-describedby={tip ? reasonId : undefined}
      onClick={handleClick}
      className={cx(
        base,
        sizes[size],
        blocked ? blockedClass : variants[variant].idle,
        !inactive && variants[variant].hover,
        loading && "cursor-progress",
        className,
      )}
      {...rest}
    >
      {loading ? (
        <LoaderCircle size={iconSize} className="animate-spin motion-reduce:animate-none" aria-hidden />
      ) : (
        Icon && <Icon size={iconSize} aria-hidden />
      )}
      {children}
    </button>
  );

  // Always wrapped, so adding or clearing disabledReason does not remount the button.
  return (
    <Tooltip content={tip} id={reasonId}>
      {button}
    </Tooltip>
  );
});

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  /** Required: becomes aria-label and the tooltip text. */
  label: string;
  icon: LucideIcon;
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon: Icon, variant = "ghost", size = "md", className, type = "button", disabled, ...rest },
  ref,
) {
  return (
    <Tooltip content={label}>
      <button
        ref={ref}
        type={type}
        aria-label={label}
        disabled={disabled}
        className={cx(
          "inline-flex items-center justify-center rounded-sm border transition-[background-color,border-color,color,box-shadow,transform] duration-150 ease-out",
          size === "sm" ? "h-9 w-9" : size === "lg" ? "h-12 w-12" : "h-11 w-11",
          disabled ? blockedClass : variants[variant].idle,
          !disabled && variants[variant].hover,
          className,
        )}
        {...rest}
      >
        <Icon size={iconSizes[size]} aria-hidden />
      </button>
    </Tooltip>
  );
});
