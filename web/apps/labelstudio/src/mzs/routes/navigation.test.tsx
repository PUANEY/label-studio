import { ToastProvider } from "@humansignal/ui";
import { act, render, waitFor } from "@testing-library/react";
import { createMemoryHistory } from "history";
import { Router } from "react-router-dom";
import { DraftGuard } from "../../components/DraftGuard/DraftGuard";
import {
  LEAVE_BLOCKER_KEY,
  LeaveBlocker,
  type LeaveBlockerCallbacks,
  leaveBlockerCallback,
} from "../../components/LeaveBlocker/LeaveBlocker";
import { navigationPriority, useNavigationGuard } from "./navigation";

function setup(onBlock: (callbacks: LeaveBlockerCallbacks) => void, active = true, settingsDirty = false) {
  function SettingsGuard() {
    useNavigationGuard(navigationPriority.settings, () => (settingsDirty ? false : undefined));
    return null;
  }
  const getUserConfirmation = mock((message: string, done: (allow: boolean) => void) => {
    expect(message).toBe(LEAVE_BLOCKER_KEY);
    leaveBlockerCallback.current = done;
  });
  const history = createMemoryHistory({ initialEntries: ["/list", "/editor"], initialIndex: 1, getUserConfirmation });
  const block = spyOn(history, "block");
  const saveDraft = mock(async () => ({ $meta: { status: 200 } }));
  const editorWindow = window as Window & { Htx?: unknown };
  const previousHtx = editorWindow.Htx;
  editorWindow.Htx = {
    annotationStore: { selected: { needsDraftSave: () => true, saveDraftImmediatelyWithResults: saveDraft } },
  };
  const view = render(
    <Router history={history}>
      <ToastProvider>
        <DraftGuard />
        <LeaveBlocker active={active} onBlock={onBlock} />
        <SettingsGuard />
      </ToastProvider>
    </Router>,
  );
  return {
    history,
    block,
    saveDraft,
    getUserConfirmation,
    cleanup() {
      view.unmount();
      editorWindow.Htx = previousHtx;
    },
  };
}

describe("shared navigation guards", () => {
  it("registers exactly one history prompt for both mounted guards", () => {
    const guards = setup(mock());
    try {
      expect(guards.block).toHaveBeenCalledTimes(1);
    } finally {
      guards.cleanup();
    }
  });

  it("cancels a Back attempt, then resumes the original POP after the form and editor finish", async () => {
    let decision: LeaveBlockerCallbacks | undefined;
    const onBlock = mock((callbacks: LeaveBlockerCallbacks) => {
      decision = callbacks;
    });
    const guards = setup(onBlock);
    const { history, saveDraft, getUserConfirmation } = guards;
    try {
      act(() => history.goBack());
      expect(history.location.pathname).toBe("/editor");
      expect(saveDraft).not.toHaveBeenCalled();
      await act(async () => decision?.cancelCallback?.());
      expect(history.location.pathname).toBe("/editor");
      expect(saveDraft).not.toHaveBeenCalled();

      act(() => history.goBack());
      expect(saveDraft).not.toHaveBeenCalled();
      await act(async () => decision?.continueCallback?.());
      expect(saveDraft).toHaveBeenCalledTimes(1);
      expect(history.location.pathname).toBe("/list");
      expect(history.action).toBe("POP");
      expect(onBlock).toHaveBeenCalledTimes(2);
      expect(getUserConfirmation).toHaveBeenCalledTimes(2);
    } finally {
      guards.cleanup();
    }
  });

  it("lets a settings guard registered last cancel before the form or editor runs", () => {
    const onBlock = mock();
    const guards = setup(onBlock, true, true);
    try {
      act(() => guards.history.push("/next"));
      expect(guards.history.location.pathname).toBe("/editor");
      expect(onBlock).not.toHaveBeenCalled();
      expect(guards.saveDraft).not.toHaveBeenCalled();
      expect(guards.block).toHaveBeenCalledTimes(1);
    } finally {
      guards.cleanup();
    }
  });

  it("lets a clean form fall through to the editor guard", async () => {
    const onBlock = mock();
    const guards = setup(onBlock, false);
    try {
      act(() => guards.history.push("/next"));
      await waitFor(() => expect(guards.history.location.pathname).toBe("/next"));
      expect(onBlock).not.toHaveBeenCalled();
      expect(guards.saveDraft).toHaveBeenCalledTimes(1);
    } finally {
      guards.cleanup();
    }
  });

  it("cancels a failed editor save and allows the next navigation attempt to retry", async () => {
    const guards = setup(mock(), false);
    try {
      guards.saveDraft.mockResolvedValueOnce({ $meta: { status: 500 } });
      await act(async () => guards.history.replace("/next"));
      expect(guards.history.location.pathname).toBe("/editor");

      await act(async () => guards.history.replace("/next"));
      expect(guards.history.location.pathname).toBe("/next");
      expect(guards.history.action).toBe("REPLACE");
      expect(guards.saveDraft).toHaveBeenCalledTimes(2);
    } finally {
      guards.cleanup();
    }
  });
});
