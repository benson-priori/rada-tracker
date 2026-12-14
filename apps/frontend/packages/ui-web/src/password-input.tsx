"use client";

import { Eye, EyeOff } from "lucide-react";
import { type InputHTMLAttributes, useState } from "react";

/** A password field with an eye button that shows or hides what was typed. The button is a plain `type="button"`
 * so it never submits the form, and it comes after the input in the tab order. Showing the
 * password does not change `autoComplete`, so password managers still recognise the field. */
export function PasswordInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const [shown, setShown] = useState(false);
  const Icon = shown ? EyeOff : Eye;

  return (
    <span className="password-input">
      <input {...props} type={shown ? "text" : "password"} />
      <button
        type="button"
        className="password-toggle"
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
        disabled={props.disabled}
        onClick={() => setShown((value) => !value)}
      >
        <Icon size={18} aria-hidden="true" />
      </button>
    </span>
  );
}
