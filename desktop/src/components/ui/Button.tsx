import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link, type LinkProps } from "react-router-dom";
import styles from "./Button.module.css";

export type ButtonTone = "default" | "ghost" | "warning" | "accent" | "danger" | "success";

type CommonProps = { tone?: ButtonTone; children: ReactNode; className?: string };

/** Botão de ação reutilizável com estados táteis e cores semânticas. */
export function Button({
  tone = "default",
  className,
  children,
  type = "button",
  ...rest
}: CommonProps & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type={type} className={[styles.button, styles[tone], className].filter(Boolean).join(" ")} {...rest}>
      {children}
    </button>
  );
}

/** Mesma aparência do botão, mas navega (ações @go-* do protótipo). */
export function LinkButton({
  tone = "default",
  className,
  children,
  ...rest
}: CommonProps & LinkProps) {
  return (
    <Link className={[styles.button, styles[tone], className].filter(Boolean).join(" ")} {...rest}>
      {children}
    </Link>
  );
}
