import { forwardRef, useId, type ButtonHTMLAttributes, type MouseEvent } from "react";
import { LoaderCircle, type LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import { Tooltip } from "./Tooltip";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "sm" | "md";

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
}

const base =
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-sm border font-medium select-none";

const sizes: Record<ButtonSize, string> = {
  sm: "h-7 px-2.5 text-sm",
  md: "h-8 px-3 text-base",
};

const variants: Record<ButtonVariant, { idle: string; hover: string }> = {
  primary: {
    idle: "border-accent-hover bg-accent text-on-accent shadow-control",
    hover: "hover:border-accent-hover hover:bg-accent-hover",
  },
  secondary: {
    idle: "border-border-strong bg-surface text-text shadow-control",
    hover: "hover:border-text-3 hover:bg-surface-2",
  },
  danger: { idle: "border-sev1-hover bg-sev1 text-on-accent shadow-control", hover: "hover:border-sev1-hover hover:bg-sev1-hover" },
  ghost: { idle: "border-transparent bg-transparent text-text-2", hover: "hover:bg-surface-3 hover:text-text" },
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", icon: Icon, loading, disabledReason, disabled, className, children, onClick, type = "button", ...rest },
  ref,
) {
  const reasonId = useId();
  const blocked = Boolean(disabled || disabledReason);
  const inactive = blocked || Boolean(loading);
  const iconSize = size === "sm" ? 13 : 14;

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
      aria-describedby={disabledReason ? reasonId : undefined}
      onClick={handleClick}
      className={cx(
        base,
        sizes[size],
        variants[variant].idle,
        !inactive && variants[variant].hover,
        blocked && "cursor-not-allowed opacity-50",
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
    <Tooltip content={disabledReason} id={reasonId}>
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
          "inline-flex items-center justify-center rounded-sm border",
          size === "sm" ? "h-7 w-7" : "h-8 w-8",
          variants[variant].idle,
          !disabled && variants[variant].hover,
          disabled && "cursor-not-allowed opacity-50",
          className,
        )}
        {...rest}
      >
        <Icon size={size === "sm" ? 14 : 16} aria-hidden />
      </button>
    </Tooltip>
  );
});
