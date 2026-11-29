import { forwardRef, useState, type ComponentProps } from "react";
import { TextField } from "./ui";

type Props = Omit<ComponentProps<typeof TextField>, "type"> & {
  id: string;
  showText?: string;
  hideText?: string;
  showLabel?: string;
  hideLabel?: string;
};

export const PasswordField = forwardRef<HTMLInputElement, Props>(function PasswordField(
  { id, showText = "Show", hideText = "Hide", showLabel = "Show password", hideLabel = "Hide password", ...rest },
  ref,
) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <TextField ref={ref} id={id} type={visible ? "text" : "password"} autoCapitalize="none" autoCorrect="off" spellCheck={false} {...rest} />
      <button
        type="button"
        className="absolute -top-1.5 right-0 min-h-8 rounded px-2 text-sm font-semibold text-brand-900 underline underline-offset-4 hover:text-brand-700"
        aria-controls={id}
        aria-label={visible ? hideLabel : showLabel}
        onClick={() => setVisible((v) => !v)}
      >
        {visible ? hideText : showText}
      </button>
    </div>
  );
});
