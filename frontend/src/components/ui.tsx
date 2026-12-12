import {
  forwardRef,
  useId,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { Link, type LinkProps } from "react-router";
import { formatPaise, paiseSign } from "../lib/money";
import { directionalPaise } from "./app/balance";
import { Icon, type IconName } from "./app/icons";

type Variant = "primary" | "secondary" | "danger" | "ghost";
type Size = "sm" | "md" | "lg";

const VARIANT_CLASSES: Record<Variant, string> = {
  primary:
    "border border-transparent bg-brand-700 bg-linear-to-b from-brand-600 to-brand-700 text-white shadow-brand hover:from-brand-700 hover:to-brand-800 active:from-brand-800 active:to-brand-900 disabled:bg-none disabled:bg-stone-200 disabled:text-stone-600 disabled:shadow-none",
  secondary:
    "border border-line-strong bg-white text-brand-800 shadow-card hover:border-brand-500 hover:bg-brand-50 active:bg-brand-100 disabled:border-stone-200 disabled:text-stone-500 disabled:shadow-none",
  danger:
    "border border-red-300 bg-white text-red-800 shadow-card hover:border-red-600 hover:bg-red-50 active:bg-red-100 disabled:border-stone-200 disabled:text-stone-500 disabled:shadow-none",
  ghost: "border border-transparent bg-transparent text-brand-800 hover:bg-brand-50 active:bg-brand-100 disabled:text-stone-500",
};

const SIZE_CLASSES: Record<Size, string> = {
  sm: "min-h-11 px-3 text-sm",
  md: "min-h-12 px-5 text-base",
  lg: "min-h-14 px-6 text-lg",
};

function buttonClasses(variant: Variant = "primary", block = false, size: Size = "md"): string {
  return [
    "inline-flex select-none items-center justify-center gap-2 rounded-control py-2 font-semibold tracking-[0.005em]",
    "transition-[transform,background-color,border-color,color,box-shadow] duration-150 ease-out-soft active:scale-[0.97] disabled:active:scale-100",
    "disabled:cursor-not-allowed",
    SIZE_CLASSES[size],
    block ? "w-full" : "",
    VARIANT_CLASSES[variant],
  ].join(" ");
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  block?: boolean;
  loading?: boolean;
  loadingText?: string;
  icon?: IconName;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", size = "md", block = false, loading = false, loadingText, icon, children, className, disabled, type, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type ?? "button"}
      className={`${buttonClasses(variant, block, size)} ${className ?? ""}`}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? (
        <>
          <span className="inline-block size-4 animate-spin rounded-full border-2 border-current border-t-transparent motion-reduce:animate-none" aria-hidden="true" />
          {loadingText ?? children}
        </>
      ) : (
        <>
          {icon ? <Icon name={icon} className="size-5" /> : null}
          {children}
        </>
      )}
    </button>
  );
});

export function LinkButton({
  variant = "primary",
  size = "md",
  block = false,
  icon,
  className,
  children,
  ...rest
}: LinkProps & { variant?: Variant; size?: Size; block?: boolean; icon?: IconName }) {
  return (
    <Link className={`${buttonClasses(variant, block, size)} ${className ?? ""}`} {...rest}>
      {icon ? <Icon name={icon} className="size-5" /> : null}
      {children}
    </Link>
  );
}

function describedBy(...ids: unknown[]): string | undefined {
  const v = ids.filter((x): x is string => typeof x === "string" && x !== "").join(" ");
  return v || undefined;
}

function FieldError({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} className="flex items-start gap-1.5 text-sm font-semibold text-red-800">
      <Icon name="alert" className="mt-0.5 size-4" />
      <span>{children}</span>
    </p>
  );
}

interface FieldShellProps {
  id: string;
  label: ReactNode;
  hint?: ReactNode;
  error?: string | undefined;
  optional?: boolean;
  children: ReactNode;
}

function FieldShell({ id, label, hint, error, optional, children }: FieldShellProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold text-stone-800 sm:text-base">
        {label}
        {optional ? <span className="ml-1 font-normal text-stone-600">(optional)</span> : null}
      </label>
      {hint ? (
        <p id={`${id}-hint`} className="text-sm text-stone-600">
          {hint}
        </p>
      ) : null}
      {children}
      {error ? <FieldError id={`${id}-error`}>{error}</FieldError> : null}
    </div>
  );
}

const INPUT_CLASSES =
  "block w-full min-h-12 rounded-control border bg-white px-3.5 py-2 text-base text-stone-900 shadow-card transition-[border-color,box-shadow,background-color] duration-150 placeholder:text-stone-500 hover:border-stone-500 focus-visible:border-brand-600 focus-visible:shadow-[0_0_0_4px_rgb(34_151_122_/_0.15)] aria-[invalid=true]:border-red-700 aria-[invalid=true]:bg-red-50/40 disabled:bg-stone-100 disabled:text-stone-600";

interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "id"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | undefined;
  optional?: boolean;
  id?: string;
  prefix?: string;
}

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { label, hint, error, optional, id, prefix, className, ...rest },
  ref,
) {
  const autoId = useId();
  const fieldId = id ?? `f${autoId.replace(/:/g, "")}`;
  const input = (
    <input
      ref={ref}
      id={fieldId}
      aria-invalid={error ? true : undefined}
      aria-describedby={describedBy(hint && `${fieldId}-hint`, error && `${fieldId}-error`)}
      className={`${INPUT_CLASSES} ${error ? "border-red-700" : "border-stone-400"} ${prefix ? "pl-9" : ""} ${className ?? ""}`}
      {...rest}
    />
  );
  return (
    <FieldShell id={fieldId} label={label} hint={hint} error={error} optional={optional}>
      {prefix ? (
        <div className="relative">
          <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-base font-semibold text-stone-600" aria-hidden="true">
            {prefix}
          </span>
          {input}
        </div>
      ) : (
        input
      )}
    </FieldShell>
  );
});

interface TextAreaProps extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | undefined;
  optional?: boolean;
  id?: string;
}

export function TextArea({ label, hint, error, optional, id, className, ...rest }: TextAreaProps) {
  const autoId = useId();
  const fieldId = id ?? `f${autoId.replace(/:/g, "")}`;
  return (
    <FieldShell id={fieldId} label={label} hint={hint} error={error} optional={optional}>
      <textarea
        id={fieldId}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hint && `${fieldId}-hint`, error && `${fieldId}-error`)}
        className={`${INPUT_CLASSES} min-h-24 ${error ? "border-red-700" : "border-stone-400"} ${className ?? ""}`}
        {...rest}
      />
    </FieldShell>
  );
}

interface SelectFieldProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "id"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | undefined;
  optional?: boolean;
  id?: string;
  options: { value: string; label: string }[];
  placeholder?: string;
}

export function SelectField({ label, hint, error, optional, id, options, placeholder, className, ...rest }: SelectFieldProps) {
  const autoId = useId();
  const fieldId = id ?? `f${autoId.replace(/:/g, "")}`;
  return (
    <FieldShell id={fieldId} label={label} hint={hint} error={error} optional={optional}>
      <div className="relative">
        <select
          id={fieldId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(hint && `${fieldId}-hint`, error && `${fieldId}-error`)}
          className={`${INPUT_CLASSES} appearance-none pr-10 ${error ? "border-red-700" : "border-stone-400"} ${className ?? ""}`}
          {...rest}
        >
          {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-stone-600">
          <Icon name="chevronDown" className="size-5" />
        </span>
      </div>
    </FieldShell>
  );
}

export interface ChoiceOption<T extends string> {
  value: T;
  label: ReactNode;
  description?: ReactNode;
}

interface ChoiceGroupProps<T extends string> {
  legend: ReactNode;
  hint?: ReactNode;
  name: string;
  options: ChoiceOption<T>[];
  value: T | "" | T[];
  onChange: (value: T) => void;
  error?: string | undefined;
  multiple?: boolean;
  id?: string;
  columns?: 1 | 2;
}

export function ChoiceGroup<T extends string>({
  legend,
  hint,
  name,
  options,
  value,
  onChange,
  error,
  multiple = false,
  id,
  columns = 1,
}: ChoiceGroupProps<T>) {
  const autoId = useId();
  const groupId = id ?? `g${autoId.replace(/:/g, "")}`;
  const selected = (v: T) => (Array.isArray(value) ? value.includes(v) : value === v);
  return (
    <fieldset
      id={groupId}
      tabIndex={-1}
      aria-invalid={error ? true : undefined}
      aria-describedby={describedBy(hint && `${groupId}-hint`, error && `${groupId}-error`)}
      className="flex flex-col gap-2"
    >
      <legend className="mb-1 text-sm font-semibold text-stone-800 sm:text-base">{legend}</legend>
      {hint ? (
        <p id={`${groupId}-hint`} className="-mt-1 text-sm text-stone-600">
          {hint}
        </p>
      ) : null}
      <div className={`grid gap-2 ${columns === 2 ? "sm:grid-cols-2" : ""}`}>
        {options.map((o) => {
          const optionId = `${groupId}-${o.value}`;
          const isOn = selected(o.value);
          return (
            <label
              key={o.value}
              htmlFor={optionId}
              className={`flex min-h-12 cursor-pointer items-start gap-3 rounded-control border px-3 py-3 transition-[border-color,background-color,transform] duration-150 active:scale-[0.99] has-[:focus-visible]:outline has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
                isOn
                  ? "border-brand-600 bg-brand-50 shadow-[inset_0_0_0_1px_var(--color-brand-600)]"
                  : error
                    ? "border-red-700 bg-white"
                    : "border-stone-300 bg-white hover:border-stone-500"
              }`}
            >
              <input
                id={optionId}
                type={multiple ? "checkbox" : "radio"}
                name={name}
                value={o.value}
                checked={isOn}
                onChange={() => onChange(o.value)}
                className="mt-0.5 size-5 shrink-0 accent-brand-700 focus-visible:outline-none"
              />
              <span className="flex flex-col">
                <span className="font-semibold text-stone-900">{o.label}</span>
                {o.description ? <span className="text-sm text-stone-600">{o.description}</span> : null}
              </span>
            </label>
          );
        })}
      </div>
      {error ? <FieldError id={`${groupId}-error`}>{error}</FieldError> : null}
    </fieldset>
  );
}

type Tone = "info" | "error" | "warning" | "success";

const TONE_CLASSES: Record<Tone, string> = {
  info: "border-sky-200 bg-sky-50 text-sky-950",
  error: "border-red-200 bg-red-50 text-red-950",
  warning: "border-amber-200 bg-amber-50 text-amber-950",
  success: "border-emerald-200 bg-emerald-50 text-emerald-950",
};

const TONE_ICON: Record<Tone, { name: IconName; className: string }> = {
  info: { name: "info", className: "text-sky-700" },
  error: { name: "alert", className: "text-red-700" },
  warning: { name: "alert", className: "text-amber-700" },
  success: { name: "checkCircle", className: "text-emerald-700" },
};

interface AlertProps {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  id?: string;
  live?: boolean;
  focusRef?: Ref<HTMLDivElement>;
  action?: ReactNode;
}

export function Alert({ tone = "info", title, children, id, live = true, focusRef, action }: AlertProps) {
  const role = live ? (tone === "error" ? "alert" : "status") : undefined;
  const icon = TONE_ICON[tone];
  return (
    <div id={id} ref={focusRef} tabIndex={focusRef ? -1 : undefined} role={role} className={`flex animate-fade-in gap-3 rounded-card border px-4 py-3 ${TONE_CLASSES[tone]}`}>
      <Icon name={icon.name} className={`mt-0.5 size-5 ${icon.className}`} />
      <div className="min-w-0 flex-1">
        {title ? <p className="font-semibold">{title}</p> : null}
        {children ? <div className={title ? "mt-0.5 text-[0.95rem]" : ""}>{children}</div> : null}
        {action ? <div className="mt-2">{action}</div> : null}
      </div>
    </div>
  );
}

export function Card({
  children,
  className,
  as: As = "section",
  labelledBy,
  padded = true,
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "article";
  labelledBy?: string;
  padded?: boolean;
}) {
  return (
    <As aria-labelledby={labelledBy} className={`rounded-card border border-line bg-white shadow-card ${padded ? "p-4 sm:p-5" : ""} ${className ?? ""}`}>
      {children}
    </As>
  );
}

export function CardHeader({ title, id, action, sub }: { title: ReactNode; id?: string; action?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
      <div className="min-w-0">
        <h2 id={id} className="text-base font-semibold text-stone-900 sm:text-lg">
          {title}
        </h2>
        {sub ? <p className="text-sm text-stone-600">{sub}</p> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

export function TextLink({ to, children, className }: { to: string; children: ReactNode; className?: string }) {
  return (
    <Link
      to={to}
      className={`inline-flex min-h-11 items-center gap-1 rounded-md font-semibold text-brand-700 hover:text-brand-900 hover:underline hover:underline-offset-4 ${className ?? ""}`}
    >
      {children}
      <Icon name="chevronRight" className="size-4" />
    </Link>
  );
}

const AMOUNT_SIZES = { sm: "text-base", md: "text-lg font-semibold", lg: "text-2xl font-bold", xl: "text-3xl font-bold sm:text-4xl" };

export function Amount({
  paise,
  size = "md",
  signed,
  tone = "plain",
}: {
  paise: string | null | undefined;
  size?: "sm" | "md" | "lg" | "xl";
  signed?: boolean;
  tone?: "plain" | "auto";
}) {
  const sign = tone === "auto" ? paiseSign(paise) : 0;
  const color = sign > 0 ? "text-emerald-800" : sign < 0 ? "text-red-800" : "";
  return <span className={`tabular whitespace-nowrap ${AMOUNT_SIZES[size]} ${color}`}>{formatPaise(paise, { signed })}</span>;
}

export const Money = Amount;

export function BalanceAmount({
  paise,
  negativeLabel,
  size = "md",
  testId,
}: {
  paise: string | null | undefined;
  negativeLabel: string;
  size?: "sm" | "md" | "lg" | "xl";
  testId?: string;
}) {
  const { amount, direction } = directionalPaise(paise, negativeLabel);
  return (
    <span className="inline-flex flex-wrap items-baseline justify-end gap-x-1.5" data-testid={testId}>
      <span className={`tabular whitespace-nowrap ${AMOUNT_SIZES[size]}`}>{amount}</span>
      {direction ? <span className="text-sm font-semibold text-accent-800">{direction}</span> : null}
    </span>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex animate-fade-in items-center justify-center gap-3 py-10 text-stone-700">
      <span className="relative inline-flex size-9 items-center justify-center" aria-hidden="true">
        <span className="absolute inset-0 rounded-full border-[3px] border-brand-100" />
        <span className="absolute inset-0 animate-spin rounded-full border-[3px] border-transparent border-t-brand-600 border-r-brand-600 motion-reduce:animate-none" />
        <span className="size-2 rounded-full bg-accent-500" />
      </span>
      <span className="font-medium">{label}</span>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <span className={`block shimmer rounded-md ${className ?? "h-4 w-full"}`} aria-hidden="true" />;
}

export function SkeletonList({ rows = 3, label = "Loading…" }: { rows?: number; label?: string }) {
  return (
    <div role="status" className="flex flex-col gap-2">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-card border border-line bg-white px-4 py-3 shadow-card">
          <Skeleton className="size-10 rounded-lg" />
          <div className="flex flex-1 flex-col gap-2">
            <Skeleton className="h-4 w-2/5" />
            <Skeleton className="h-3 w-3/5" />
          </div>
          <Skeleton className="h-5 w-16" />
        </div>
      ))}
    </div>
  );
}

export function RefBadge({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md border border-stone-300 bg-stone-100 px-1.5 py-0.5 font-mono text-[0.8rem] font-semibold text-stone-800">
      {children}
    </span>
  );
}

export type BadgeTone = "neutral" | "brand" | "success" | "warning" | "danger" | "info" | "accent";

const BADGE_TONES: Record<BadgeTone, string> = {
  neutral: "bg-stone-100 text-stone-800 ring-stone-300",
  brand: "bg-brand-50 text-brand-800 ring-brand-200",
  success: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  warning: "bg-amber-50 text-amber-900 ring-amber-300",
  danger: "bg-red-50 text-red-800 ring-red-200",
  info: "bg-sky-50 text-sky-900 ring-sky-200",
  accent: "bg-accent-50 text-accent-800 ring-accent-200",
};

export function Badge({ tone = "neutral", children, dot = false, testId }: { tone?: BadgeTone; children: ReactNode; dot?: boolean; testId?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap ring-1 ring-inset transition-colors ${BADGE_TONES[tone]}`}
      data-testid={testId}
    >
      {dot ? <span className="size-1.5 rounded-full bg-current" aria-hidden="true" /> : null}
      {children}
    </span>
  );
}

const STATUS_PILL: Record<string, { tone: BadgeTone; label: string }> = {
  draft: { tone: "warning", label: "Not saved yet" },
  awaiting_confirmation: { tone: "warning", label: "Not saved yet" },
  needs_input: { tone: "warning", label: "Needs details" },
  saved: { tone: "success", label: "Saved" },
  confirmed: { tone: "success", label: "Saved" },
  blocked: { tone: "danger", label: "Blocked" },
  expired: { tone: "neutral", label: "Expired" },
  cancelled: { tone: "neutral", label: "Cancelled" },
  open: { tone: "brand", label: "Open" },
  closed: { tone: "neutral", label: "Closed" },
  ready_to_close: { tone: "accent", label: "Ready to settle" },
  intake_pending: { tone: "info", label: "Intake pending" },
  failed: { tone: "danger", label: "Failed" },
};

export function StatusPill({ status, label, testId }: { status: string; label?: string; testId?: string }) {
  const meta = STATUS_PILL[status] ?? { tone: "neutral" as const, label: status.replace(/_/g, " ") };
  return (
    <Badge tone={meta.tone} dot testId={testId}>
      {label ?? meta.label}
    </Badge>
  );
}

export function KeyValues({ items }: { items: { label: ReactNode; value: ReactNode }[] }) {
  return (
    <dl className="divide-y divide-line">
      {items.map((item, i) => (
        <div key={i} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2.5">
          <dt className="text-stone-600">{item.label}</dt>
          <dd className="min-w-0 text-right font-semibold break-words text-stone-900">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface PageHeaderProps {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
  back?: { to: string; label: string };
  id?: string;
}

export function PageHeader({ title, subtitle, actions, eyebrow, back, id }: PageHeaderProps) {
  return (
    <div className="mb-5 flex animate-fade-up flex-col gap-3 sm:mb-6 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {back ? (
          <Link to={back.to} className="mb-1 -ml-1 inline-flex min-h-11 items-center gap-1 rounded-md pr-2 pl-1 text-sm font-semibold text-stone-600 transition-colors hover:text-brand-800">
            <Icon name="chevronRight" className="size-4 rotate-180" />
            {back.label}
          </Link>
        ) : null}
        {eyebrow ? <p className="text-sm font-semibold tracking-wide text-brand-700">{eyebrow}</p> : null}
        <h1 id={id} className="text-2xl font-bold tracking-tight text-stone-900 sm:text-3xl sm:leading-tight" tabIndex={-1}>
          {title}
        </h1>
        {subtitle ? <p className="mt-1 text-stone-600">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2 sm:shrink-0 sm:justify-end">{actions}</div> : null}
    </div>
  );
}

export function PageTitle({ children, sub, id, actions }: { children: ReactNode; sub?: ReactNode; id?: string; actions?: ReactNode }) {
  return <PageHeader title={children} subtitle={sub} id={id} actions={actions} />;
}

export function EmptyState({
  icon = "inbox",
  title,
  children,
  action,
  compact = false,
}: {
  icon?: IconName;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={`flex animate-fade-in flex-col items-center rounded-card border border-dashed border-line-strong bg-surface-muted text-center ${compact ? "px-4 py-5" : "px-6 py-10"}`}>
      <span className="relative flex size-14 items-center justify-center rounded-2xl bg-linear-to-br from-brand-50 to-brand-100 text-brand-700 shadow-card ring-1 ring-brand-200/60">
        <Icon name={icon} className="size-7" />
        <span className="absolute -top-1 -right-1 size-3 rounded-full bg-accent-400 ring-2 ring-white" aria-hidden="true" />
      </span>
      <p className="mt-3 font-semibold text-stone-900">{title}</p>
      {children ? <div className="mt-1 max-w-sm text-sm text-stone-600">{children}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

type StatTone = "brand" | "accent" | "success" | "warning" | "danger" | "neutral";

const STAT_ICON_TONES: Record<StatTone, string> = {
  brand: "bg-brand-50 text-brand-700",
  accent: "bg-accent-50 text-accent-700",
  success: "bg-emerald-50 text-emerald-700",
  warning: "bg-amber-50 text-amber-700",
  danger: "bg-red-50 text-red-700",
  neutral: "bg-stone-100 text-stone-700",
};

export function StatTile({
  label,
  value,
  sub,
  icon,
  tone = "brand",
  to,
  loading = false,
  testId,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: IconName;
  tone?: StatTone;
  to?: string;
  loading?: boolean;
  testId?: string;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 text-[13px] leading-snug font-medium text-stone-600 sm:text-sm">{label}</p>
        {icon ? (
          <span className={`flex size-10 shrink-0 items-center justify-center rounded-xl ${STAT_ICON_TONES[tone]}`}>
            <Icon name={icon} className="size-5" />
          </span>
        ) : null}
      </div>
      {loading ? (
        <div className="mt-1 flex flex-col gap-2">
          <Skeleton className="h-7 w-3/4" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      ) : (
        <>
          <div className="mt-0.5 text-xl font-bold tracking-tight text-stone-900 sm:text-2xl">{value}</div>
          {sub ? <div className="mt-1 text-sm text-stone-600">{sub}</div> : null}
        </>
      )}
    </>
  );
  const cls = "flex min-w-0 flex-col rounded-card border border-line bg-white p-4 shadow-card";
  if (to) {
    return (
      <Link to={to} className={`${cls} lift press hover:border-brand-300`} data-testid={testId} aria-busy={loading || undefined}>
        {body}
      </Link>
    );
  }
  return (
    <div className={cls} data-testid={testId} aria-busy={loading || undefined}>
      {body}
    </div>
  );
}

export function ErrorSummary({ errors, title = "Please fix these before continuing", focusRef }: { errors: { id: string; message: string }[]; title?: string; focusRef?: Ref<HTMLDivElement> }) {
  if (errors.length === 0) return null;
  return (
    <Alert tone="error" title={title} focusRef={focusRef}>
      <ul className="list-disc pl-5">
        {errors.map((e) => (
          <li key={e.id}>
            <a className="underline underline-offset-2" href={`#${e.id}`}>
              {e.message}
            </a>
          </li>
        ))}
      </ul>
    </Alert>
  );
}
