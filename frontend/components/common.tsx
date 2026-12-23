"use client";
import { useEffect, useRef, useId } from "react";
import Image from "next/image";
import { ArrowLeft, X } from "lucide-react";
export function Brand() {
  return (
    <span className="brand">
      <Image
        src="/hydrogen-h.svg"
        alt=""
        width={35}
        height={35}
        unoptimized
        loading="eager"
      />
      氢研
    </span>
  );
}
export function Notice({ text }: { text: string }) {
  return text ? (
    <p role="alert" className="notice">
      {text}
    </p>
  ) : null;
}
export function Back({
  href = "/reports",
  children = "返回工作台",
}: {
  href?: string;
  children?: React.ReactNode;
}) {
  return (
    <a className="back" href={href}>
      <ArrowLeft size={18} />
      {children}
    </a>
  );
}
export function Modal({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const label = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!,
      opener = document.activeElement;
    el.showModal();
    el.querySelector<HTMLInputElement>('input[type="search"]')?.focus();
    return () => {
      el.close();
      if (opener instanceof HTMLElement) opener.focus();
    };
  }, []);
  return (
    <dialog aria-labelledby={label} ref={ref} onCancel={onClose}>
      <div className="between">
        <h2 id={label}>{title}</h2>
        <button aria-label="关闭" onClick={onClose} className="icon">
          <X size={19} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
