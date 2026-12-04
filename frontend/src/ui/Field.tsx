import {
  cloneElement,
  forwardRef,
  isValidElement,
  useId,
  type InputHTMLAttributes,
  type ReactElement,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { ChevronDown } from "lucide-react";
import { cx } from "./lib/cx";

const control =
  "w-full rounded-sm border px-3.5 text-base text-text placeholder:text-text-3 transition-[border-color,box-shadow] duration-150 " +
  "focus:outline-none focus:ring-4 focus:ring-accent-soft disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-text-3";
const borderOk = "border-border-strong hover:border-accent-border focus:border-accent";
const borderBad = "border-sev1";

export interface FieldProps {
  label: ReactNode;
  /** One line of guidance under the control. */
  hint?: ReactNode;
  /** Replaces the hint and marks the control invalid. */
  error?: ReactNode;
  /** A single Input, Textarea or Select; it receives id, aria-describedby and aria-invalid. */
  children: ReactNode;
  className?: string;
}

export function Field({ label, hint, error, children, className }: FieldProps) {
  const id = useId();
  const msgId = `${id}-msg`;
  const message = error ?? hint;
  const control = isValidElement(children)
    ? cloneElement(children as ReactElement<Record<string, unknown>>, {
        id,
        "aria-describedby": message ? msgId : undefined,
        "aria-invalid": error ? true : undefined,
      })
    : children;
  return (
    <div className={cx("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-sm font-semibold text-text">
        {label}
      </label>
      {control}
      {message && (
        <p id={msgId} className={cx("text-sm", error ? "text-sev1" : "text-text-3")}>
          {message}
        </p>
      )}
    </div>
  );
}

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  mono?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input({ mono, className, ...rest }, ref) {
  const invalid = rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  return (
    <input
      ref={ref}
      className={cx(control, "h-11 bg-surface", invalid ? borderBad : borderOk, mono && "font-mono text-sm", className)}
      {...rest}
    />
  );
});

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  mono?: boolean;
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea({ mono, className, ...rest }, ref) {
  const invalid = rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  return (
    <textarea
      ref={ref}
      className={cx(control, "min-h-24 resize-y bg-surface py-2.5", invalid ? borderBad : borderOk, mono && "font-mono text-sm", className)}
      {...rest}
    />
  );
});

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "children" | "size"> {
  options: SelectOption[];
  /** sm (36px) sits beside a small button in a table row or a panel header; md (44px) is the default. */
  size?: "sm" | "md";
  /** Adds a first, empty option, e.g. "Any status". */
  placeholder?: string;
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { options, placeholder, className, size = "md", ...rest },
  ref,
) {
  const invalid = rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  // Full width unless the caller gives a width; `w-full` would otherwise override a className such as `w-36`.
  const sized = /(^|\s)(w-|min-w-|max-w-)/.test(className ?? "");
  return (
    <span className={cx("relative inline-flex", !sized && "w-full", className)}>
      <select
        ref={ref}
        className={cx(
          control,
          // A select is pressed, not typed into: it carries a light fill that turns green under the pointer.
          "cursor-pointer appearance-none bg-surface-2 font-medium hover:bg-accent-soft",
          size === "sm" ? "h-9 pr-8 text-sm" : "h-11 pr-10",
          invalid ? borderBad : borderOk,
        )}
        {...rest}
      >
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown
        size={size === "sm" ? 16 : 18}
        aria-hidden
        className={cx("pointer-events-none absolute top-1/2 -translate-y-1/2 text-text-2", size === "sm" ? "right-2.5" : "right-3")}
      />
    </span>
  );
});
