import { useDialog, useLoadingBar, useMessage, useNotification } from "naive-ui";

export function useAppFeedback() {
  const message = useMessage();
  const notification = useNotification();
  const dialog = useDialog();
  const loading = useLoadingBar();

  return {
    message,
    notification,
    loading,
    confirm(options: { title: string; content: string; positiveText?: string; negativeText?: string }): Promise<boolean> {
      return new Promise((resolve) => {
        dialog.warning({
          class: "rvm-confirm-dialog",
          title: options.title,
          content: options.content,
          positiveText: options.positiveText ?? "确认",
          negativeText: options.negativeText ?? "取消",
          onPositiveClick: () => resolve(true),
          onNegativeClick: () => resolve(false),
          onClose: () => resolve(false),
          onEsc: () => resolve(false),
          onAfterEnter: () => {
            document.querySelector<HTMLElement>(".rvm-confirm-dialog")?.setAttribute("aria-label", options.title);
          },
        });
      });
    },
  };
}
