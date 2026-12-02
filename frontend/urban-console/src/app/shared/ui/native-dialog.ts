/**
 * Opens and closes a native <dialog> as a modal (the side panel and the confirm dialog share this). A modal <dialog> keeps
 * focus inside, makes the page behind inert and turns Esc into a "cancel" event. Closing waits for the closing animation
 * (none under reduced motion) and then puts focus back where it was before opening, normally the row or button that
 * opened it (spec section 5: "focus returns to the row").
 */
export class NativeDialog {
  private returnTo: HTMLElement | null = null;
  private closing = false;

  constructor(private readonly closingClass = '') {}

  open(dialog: HTMLDialogElement, focus?: HTMLElement | null): void {
    if (dialog.open && !this.closing) return;
    if (dialog.open) dialog.close(); // reopened while closing: start again
    this.closing = false;
    dialog.classList.remove(this.closingClass || 'pj-none');
    this.returnTo = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialog.showModal();
    focus?.focus();
  }

  close(dialog: HTMLDialogElement): void {
    if (!dialog.open || this.closing) return;
    const done = () => {
      if (!this.closing) return;
      this.closing = false;
      dialog.classList.remove(this.closingClass || 'pj-none');
      dialog.close();
      const back = this.returnTo;
      this.returnTo = null;
      if (back?.isConnected) back.focus();
    };
    this.closing = true;
    if (!this.closingClass) return done();
    dialog.classList.add(this.closingClass);
    const running = typeof dialog.getAnimations === 'function' ? dialog.getAnimations() : [];
    if (!running.length) return done();
    Promise.all(running.map((a) => a.finished)).then(done, done);
  }
}
