import { forwardRef, useId, type InputHTMLAttributes, type ReactNode } from "react";
import { cx } from "./lib/cx";

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "onChange" | "children"> {
  /** The visible label; clicking it toggles the box. */
  label: ReactNode;
  /** Called with the new state. */
  onChange?: (checked: boolean) => void;
  /** One line under the label: what turning it on does. */
  hint?: ReactNode;
  /** Render the label in IBM Plex Mono (rule ids, flag names). */
  mono?: boolean;
}

/** A native checkbox with its label, in the accent colour. Keyboard and screen readers get the real input. */
export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, onChange, hint, mono, disabled, className, id, ...rest },
  ref,
) {
  const auto = useId();
  const inputId = id ?? auto;
  const hintId = hint ? `${inputId}-hint` : undefined;
  return (
    // The whole row is the target: it tints under the pointer, like every other pressable control.
    <div
      className={cx(
        "-mx-2 inline-flex items-start gap-2.5 rounded-sm px-2 py-1.5 transition-colors duration-150",
        !disabled && "hover:bg-accent-soft",
        className,
      )}
    >
      <input
        ref={ref}
        id={inputId}
        type="checkbox"
        disabled={disabled}
        aria-describedby={hintId}
        onChange={(e) => onChange?.(e.target.checked)}
        className="mt-[3px] h-[18px] w-[18px] shrink-0 cursor-pointer accent-accent disabled:cursor-not-allowed"
        {...rest}
      />
      <div className="min-w-0">
        <label
          htmlFor={inputId}
          className={cx("cursor-pointer text-text", mono && "font-mono text-sm", disabled && "cursor-not-allowed text-text-3")}
        >
          {label}
        </label>
        {hint && (
          <p id={hintId} className="m-0 text-sm text-text-3">
            {hint}
          </p>
        )}
      </div>
    </div>
  );
});
