import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { cx } from "./lib/cx";
import { useModal } from "./lib/useModal";
import { Button, IconButton } from "./Button";
import { Field, Textarea } from "./Field";

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  /** Buttons, right-aligned. */
  footer?: ReactNode;
  size?: "sm" | "md" | "lg";
  /** False while a request is in flight, so Escape and the backdrop do not close it. */
  dismissible?: boolean;
}

const widths = { sm: "max-w-[400px]", md: "max-w-[520px]", lg: "max-w-[720px]" };

export function Dialog({ open, onClose, title, description, children, footer, size = "md", dismissible = true }: DialogProps) {
  const panel = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  useModal(open, onClose, panel, dismissible);
  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-overlay px-3 pt-[6vh] pb-8 sm:px-4 sm:pt-[12vh]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && dismissible) onClose();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        tabIndex={-1}
        className={cx("w-full rounded-md border border-border bg-surface shadow-dialog focus:outline-none", widths[size])}
      >
        <header className="flex items-start justify-between gap-3 border-b border-border px-4 py-4 sm:px-6">
          <div className="min-w-0">
            <h2 id={titleId} className="text-md font-semibold text-text">
              {title}
            </h2>
            {description && (
              <p id={descId} className="mt-0.5 text-text-2">
                {description}
              </p>
            )}
          </div>
          <IconButton label="Close" icon={X} size="sm" onClick={onClose} disabled={!dismissible} />
        </header>
        {children && <div className="px-4 py-4 sm:px-6 sm:py-5">{children}</div>}
        {footer && <footer className="flex flex-wrap justify-end gap-3 border-t border-border bg-surface-2 px-4 py-4 sm:px-6">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export interface ConfirmDialogProps {
  open: boolean;
  onCancel: () => void;
  /** Receives the trimmed reason. A returned promise keeps the dialog busy until it settles. */
  onConfirm: (reason: string) => void | Promise<void>;
  title: ReactNode;
  description?: ReactNode;
  /** Extra detail above the reason field: target, args, guard results. */
  children?: ReactNode;
  confirmLabel: string;
  tone?: "primary" | "danger";
  /** Risky actions require a written reason (default). */
  requireReason?: boolean;
  reasonLabel?: string;
  reasonPlaceholder?: string;
  minReasonLength?: number;
  /** Error from the last attempt, e.g. the API's message for a 409. */
  error?: ReactNode;
  loading?: boolean;
}

/** Confirmation for actions that change state. The reason is recorded with the decision. */
export function ConfirmDialog({
  open,
  onCancel,
  onConfirm,
  title,
  description,
  children,
  confirmLabel,
  tone = "primary",
  requireReason = true,
  reasonLabel = "Reason",
  reasonPlaceholder = "Recorded in the incident history",
  minReasonLength = 3,
  error,
  loading,
}: ConfirmDialogProps) {
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  // Set when the person pressed confirm without a reason: the field then says what is missing.
  const [tried, setTried] = useState(false);
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const busy = Boolean(loading || pending);

  useEffect(() => {
    if (open) {
      setReason("");
      setTried(false);
    }
  }, [open]);

  const trimmed = reason.trim();
  const missing = requireReason && trimmed.length < minReasonLength;

  const submit = async () => {
    if (busy) return;
    if (missing) {
      // The confirm button stays pressable: a silent no-op reads as a broken button.
      setTried(true);
      reasonRef.current?.focus();
      return;
    }
    const result = onConfirm(trimmed);
    if (result instanceof Promise) {
      setPending(true);
      try {
        await result;
      } finally {
        setPending(false);
      }
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title={title}
      description={description}
      dismissible={!busy}
      footer={
        <>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={tone === "danger" ? "danger" : "primary"}
            onClick={submit}
            loading={busy}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {children}
        {requireReason && (
          <Field
            label={reasonLabel}
            hint={`Required, at least ${minReasonLength} characters`}
            error={tried && missing ? `Write a ${reasonLabel.toLowerCase()} first (at least ${minReasonLength} characters)` : undefined}
          >
            <Textarea
              ref={reasonRef}
              data-autofocus
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={reasonPlaceholder}
              rows={3}
              disabled={busy}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void submit();
              }}
            />
          </Field>
        )}
        {error && (
          <p role="alert" className="text-sev1">
            {error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  /** Mono ID or one-line context under the title. */
  subtitle?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  width?: number;
}

/** Right-hand panel for evidence and detail; the page behind stays in view. */
export function Drawer({ open, onClose, title, subtitle, children, footer, width = 520 }: DrawerProps) {
  const panel = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useModal(open, onClose, panel);
  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex justify-end bg-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={{ width, maxWidth: "100vw" }}
        className="flex h-full flex-col border-l border-border bg-surface shadow-dialog focus:outline-none"
      >
        <header className="flex items-start justify-between gap-3 border-b border-border px-4 py-4 sm:px-6">
          <div className="min-w-0">
            <h2 id={titleId} className="truncate text-md font-semibold text-text">
              {title}
            </h2>
            {subtitle && <div className="mt-0.5 truncate text-text-2">{subtitle}</div>}
          </div>
          <IconButton label="Close" icon={X} size="sm" onClick={onClose} />
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-6 sm:py-5">{children}</div>
        {footer && <footer className="flex flex-wrap justify-end gap-3 border-t border-border bg-surface-2 px-4 py-4 sm:px-6">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}
