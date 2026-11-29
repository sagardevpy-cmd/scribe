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
import { formatPaise } from "../lib/money";

type Variant = "primary" | "secondary" | "danger" | "ghost";

const VARIANT_CLASSES: Record<Variant, string> = {
  primary: "bg-brand-800 text-white hover:bg-brand-900 disabled:bg-stone-300 disabled:text-stone-700 border border-transparent",
  secondary: "bg-white text-brand-900 border-2 border-brand-800 hover:bg-brand-50 disabled:text-stone-500 disabled:border-stone-300",
  danger: "bg-white text-red-800 border-2 border-red-700 hover:bg-red-50 disabled:text-stone-500 disabled:border-stone-300",
  ghost: "bg-transparent text-brand-900 underline underline-offset-4 hover:bg-brand-50 border border-transparent",
};

function buttonClasses(variant: Variant = "primary", block = false): string {
  return [
    "inline-flex min-h-12 items-center justify-center gap-2 rounded-xl px-5 py-3 text-base font-semibold transition-colors",
    "disabled:cursor-not-allowed",
    block ? "w-full" : "",
    VARIANT_CLASSES[variant],
  ].join(" ");
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  block?: boolean;
  loading?: boolean;
  loadingText?: string;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", block = false, loading = false, loadingText, children, className, disabled, type, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type ?? "button"}
      className={`${buttonClasses(variant, block)} ${className ?? ""}`}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? (
        <>
          <span className="inline-block size-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden="true" />
          {loadingText ?? children}
        </>
      ) : (
        children
      )}
    </button>
  );
});

export function LinkButton({ variant = "primary", block = false, className, ...rest }: LinkProps & { variant?: Variant; block?: boolean }) {
  return <Link className={`${buttonClasses(variant, block)} ${className ?? ""}`} {...rest} />;
}

function describedBy(...ids: unknown[]): string | undefined {
  const v = ids.filter((x): x is string => typeof x === "string" && x !== "").join(" ");
  return v || undefined;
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
      <label htmlFor={id} className="text-base font-semibold text-stone-900">
        {label}
        {optional ? <span className="ml-1 font-normal text-stone-600">(optional)</span> : null}
      </label>
      {hint ? (
        <p id={`${id}-hint`} className="text-sm text-stone-600">
          {hint}
        </p>
      ) : null}
      {children}
      {error ? (
        <p id={`${id}-error`} className="flex items-start gap-1 text-sm font-semibold text-red-800">
          <span aria-hidden="true">!</span>
          <span>{error}</span>
        </p>
      ) : null}
    </div>
  );
}

const INPUT_CLASSES =
  "block w-full min-h-12 rounded-xl border-2 bg-white px-3 py-2 text-lg text-stone-900 placeholder:text-stone-500 aria-[invalid=true]:border-red-700";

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
          <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-lg text-stone-600" aria-hidden="true">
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
      <select
        id={fieldId}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(hint && `${fieldId}-hint`, error && `${fieldId}-error`)}
        className={`${INPUT_CLASSES} ${error ? "border-red-700" : "border-stone-400"} ${className ?? ""}`}
        {...rest}
      >
        {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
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
      <legend className="mb-1 text-base font-semibold text-stone-900">{legend}</legend>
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
              className={`flex min-h-12 cursor-pointer items-start gap-3 rounded-xl border-2 px-3 py-3 has-[:focus-visible]:outline has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
                isOn ? "border-brand-800 bg-brand-50" : error ? "border-red-700 bg-white" : "border-stone-300 bg-white"
              }`}
            >
              <input
                id={optionId}
                type={multiple ? "checkbox" : "radio"}
                name={name}
                value={o.value}
                checked={isOn}
                onChange={() => onChange(o.value)}
                className="mt-1 size-5 shrink-0 accent-brand-800 focus-visible:outline-none"
              />
              <span className="flex flex-col">
                <span className="font-semibold">{o.label}</span>
                {o.description ? <span className="text-sm text-stone-600">{o.description}</span> : null}
              </span>
            </label>
          );
        })}
      </div>
      {error ? (
        <p id={`${groupId}-error`} className="flex items-start gap-1 text-sm font-semibold text-red-800">
          <span aria-hidden="true">!</span>
          <span>{error}</span>
        </p>
      ) : null}
    </fieldset>
  );
}

type Tone = "info" | "error" | "warning" | "success";

const TONE_CLASSES: Record<Tone, string> = {
  info: "border-sky-700 bg-sky-50 text-sky-950",
  error: "border-red-700 bg-red-50 text-red-950",
  warning: "border-amber-600 bg-amber-50 text-amber-950",
  success: "border-brand-700 bg-brand-50 text-brand-900",
};

interface AlertProps {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  id?: string;
  live?: boolean;
  focusRef?: Ref<HTMLDivElement>;
}

export function Alert({ tone = "info", title, children, id, live = true, focusRef }: AlertProps) {
  const role = live ? (tone === "error" ? "alert" : "status") : undefined;
  return (
    <div
      id={id}
      ref={focusRef}
      tabIndex={focusRef ? -1 : undefined}
      role={role}
      className={`rounded-xl border-l-4 px-4 py-3 ${TONE_CLASSES[tone]}`}
    >
      {title ? <p className="font-bold">{title}</p> : null}
      {children ? <div className={title ? "mt-1" : ""}>{children}</div> : null}
    </div>
  );
}

export function Card({ children, className, as: As = "section", labelledBy }: { children: ReactNode; className?: string; as?: "section" | "div" | "article"; labelledBy?: string }) {
  return (
    <As aria-labelledby={labelledBy} className={`rounded-2xl border border-stone-200 bg-white p-4 shadow-sm ${className ?? ""}`}>
      {children}
    </As>
  );
}

export function Amount({ paise, size = "md", signed }: { paise: string | null | undefined; size?: "sm" | "md" | "lg" | "xl"; signed?: boolean }) {
  const sizes = { sm: "text-base", md: "text-lg font-semibold", lg: "text-2xl font-bold", xl: "text-4xl font-bold" };
  return <span className={`tabular whitespace-nowrap ${sizes[size]}`}>{formatPaise(paise, { signed })}</span>;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-3 py-8 text-stone-700">
      <span className="inline-block size-5 animate-spin rounded-full border-2 border-brand-800 border-t-transparent" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function RefBadge({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md border border-stone-400 bg-stone-100 px-1.5 py-0.5 font-mono text-sm font-semibold text-stone-800">
      {children}
    </span>
  );
}

export function KeyValues({ items }: { items: { label: ReactNode; value: ReactNode }[] }) {
  return (
    <dl className="divide-y divide-stone-200">
      {items.map((item, i) => (
        <div key={i} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2">
          <dt className="text-stone-600">{item.label}</dt>
          <dd className="min-w-0 text-right font-semibold break-words">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function PageTitle({ children, sub, id }: { children: ReactNode; sub?: ReactNode; id?: string }) {
  return (
    <div className="mb-4">
      <h1 id={id} className="text-2xl font-bold tracking-tight text-stone-900 sm:text-3xl" tabIndex={-1}>
        {children}
      </h1>
      {sub ? <p className="mt-1 text-stone-600">{sub}</p> : null}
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
