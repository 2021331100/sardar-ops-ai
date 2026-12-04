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
  "w-full rounded-sm border bg-surface px-2.5 text-base text-text placeholder:text-text-3 disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-text-3";
const borderOk = "border-border-strong hover:border-text-3 focus:border-accent";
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
    <div className={cx("flex flex-col gap-1", className)}>
      <label htmlFor={id} className="text-sm font-medium text-text-2">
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
      className={cx(control, "h-8", invalid ? borderBad : borderOk, mono && "font-mono text-sm", className)}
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
      className={cx(control, "min-h-16 resize-y py-1.5", invalid ? borderBad : borderOk, mono && "font-mono text-sm", className)}
      {...rest}
    />
  );
});

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "children"> {
  options: SelectOption[];
  /** Adds a first, empty option, e.g. "Any status". */
  placeholder?: string;
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { options, placeholder, className, ...rest },
  ref,
) {
  const invalid = rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  return (
    <span className={cx("relative inline-flex w-full", className)}>
      <select ref={ref} className={cx(control, "h-8 appearance-none pr-7", invalid ? borderBad : borderOk)} {...rest}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown size={14} aria-hidden className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 text-text-2" />
    </span>
  );
});
