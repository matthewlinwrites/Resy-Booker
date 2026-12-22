import { useLayoutEffect, useRef, type ReactNode } from "react";

interface Props {
  label: string;
  onClose: () => void;
  children: ReactNode;
}

/** A pop-up over the current page. Escape or a click outside closes it. */
export default function Modal({ label, onClose, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  // Layout effect: its cleanup runs while the dialog is still on the page, so focus can go back.
  useLayoutEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close(); // hands focus back to whatever opened it
  }, []);
  return (
    <dialog
      ref={ref}
      className="modal"
      aria-label={label}
      onCancel={(e) => {
        e.preventDefault(); // the parent takes it away; don't leave it closed but mounted
        onClose();
      }}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      {children}
    </dialog>
  );
}
