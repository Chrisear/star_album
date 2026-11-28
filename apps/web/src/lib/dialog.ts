import dialogPolyfill from 'dialog-polyfill';

export function showDialog(dialog: HTMLDialogElement | null) {
  if (!dialog || dialog.open) return;
  if (typeof dialog.showModal !== 'function') {
    dialogPolyfill.registerDialog(dialog);
    dialog.classList.add('polyfilled-dialog');
  }
  dialog.showModal();
}
