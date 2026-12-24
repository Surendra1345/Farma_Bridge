import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

/** Open dialogs, newest last. */
const open: HTMLElement[] = [];

type Props = { title: string; onClose: () => void; children: ReactNode; side?: "bottom" | "right"; wide?: boolean };

/** Modal surface: bottom sheet on mobile, centered dialog on desktop, or right drawer. */
export function Sheet({ title, onClose, children, side = "bottom", wide }: Props) {
  const panel = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const self = panel.current!;
    const opener = document.activeElement as HTMLElement | null;
    open.push(self);
    document.body.style.overflow = "hidden";
    if (!self.contains(document.activeElement)) self.focus();    // keeps an autoFocus input if there is one
    const onKey = (e: KeyboardEvent) => {
      if (open[open.length - 1] !== self) return;
      if (e.key === "Escape") { e.stopImmediatePropagation(); close.current(); return; }
      if (e.key !== "Tab") return;
      const items = [...self.querySelectorAll<HTMLElement>('a[href],button:not(:disabled),input:not(:disabled),select,textarea,[tabindex="0"]')];
      if (items.length === 0) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === self)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey, true);    // capture: runs before the chat bubble's own Escape handler
    return () => {
      window.removeEventListener("keydown", onKey, true);
      open.splice(open.indexOf(self), 1);
      if (open.length === 0) document.body.style.overflow = "";
      opener?.focus?.();
    };
  }, []);

  const position =
    side === "right"
      ? "right-0 top-0 h-dvh w-72"
      : `inset-x-0 bottom-0 mx-auto ${wide ? "max-w-2xl" : "max-w-lg"} rounded-t-3xl md:inset-auto md:left-1/2 md:top-1/2 md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-3xl`;

  return (
    <>
      <div className="fixed inset-0 z-40 bg-slate-950/40" onClick={onClose} aria-hidden />
      <section ref={panel} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={`outline-none fixed z-50 w-full overflow-y-auto bg-white p-6 shadow-2xl max-h-[92dvh] ${position}`}>
        <button className="icon-button absolute right-4 top-4" aria-label="Close" onClick={onClose}><X size={20} /></button>
        {children}
      </section>
    </>
  );
}
