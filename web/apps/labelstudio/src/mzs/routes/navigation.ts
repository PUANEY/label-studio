import type { Action, History, Location } from "history";
import { useEffect, useRef } from "react";
import { useHistory } from "react-router";

export const LEAVE_BLOCKER_KEY = "LEAVE_BLOCKER";

type Confirmation = (allow: boolean) => void;
let receiveConfirmation: ((confirm: Confirmation) => void) | undefined;

// App's history v4 getUserConfirmation assigns this synchronously after the prompt returns.
// Capture the callback for this attempt before another history can supply its own callback.
export const leaveBlockerCallback = {
  set current(confirm: Confirmation | undefined) {
    const receive = receiveConfirmation;
    receiveConfirmation = undefined;
    if (confirm) receive?.(confirm);
  },
};

export const navigationPriority = { settings: 200, form: 100, editor: 0 } as const;

type NavigationAttempt = { location: Location; action: Action };
/** Return undefined to pass, false to cancel, or resolve true to proceed to the next guard. */
export type NavigationGuard = (attempt: NavigationAttempt) => boolean | Promise<boolean> | undefined;

type Registration = { priority: number; check: NavigationGuard };
type Pending = { guard?: Registration; confirm?: Confirmation; cancelled?: boolean };
const coordinators = new WeakMap<History, ReturnType<typeof createCoordinator>>();

function createCoordinator(history: History) {
  const registrations = new Set<Registration>();
  let pending: Pending | undefined;

  function finish(attempt: Pending, allow: boolean) {
    if (pending !== attempt) return;
    pending = undefined;
    attempt.confirm?.(allow && !attempt.cancelled);
  }

  const unblock = history.block((location, action) => {
    if (pending) {
      if (action !== "POP") return false;
      // The browser has already moved. Cancel against the latest POP target so
      // history can restore the original URL, and keep the existing dialog open.
      const attempt = pending;
      attempt.cancelled = true;
      receiveConfirmation = (confirm) => {
        attempt.confirm = confirm;
      };
      return LEAVE_BLOCKER_KEY;
    }

    const attempt: Pending = {};
    pending = attempt;
    const guards = [...registrations].sort((a, b) => b.priority - a.priority)[Symbol.iterator]();

    function checkNext(): boolean | Promise<boolean> {
      for (const guard of guards) {
        if (!registrations.has(guard)) continue;
        attempt.guard = guard;
        const decision = guard.check({ location, action });
        if (decision === false) return false;
        if (decision && typeof decision !== "boolean") {
          return decision.then((allow) => allow && pending === attempt && !attempt.cancelled && checkNext());
        }
      }
      return true;
    }

    try {
      const decision = checkNext();
      if (typeof decision === "boolean") {
        pending = undefined;
        return decision ? undefined : false;
      }
      receiveConfirmation = (confirm) => {
        attempt.confirm = confirm;
      };
      void decision.then(
        (allow) => finish(attempt, allow),
        () => finish(attempt, false),
      );
      return LEAVE_BLOCKER_KEY;
    } catch {
      pending = undefined;
      return false;
    }
  });

  return {
    register(registration: Registration) {
      registrations.add(registration);
      return () => {
        registrations.delete(registration);
        if (pending?.guard === registration) finish(pending, false);
        if (registrations.size === 0) {
          unblock();
          coordinators.delete(history);
        }
      };
    },
  };
}

// Higher priorities run first. Settings owns its confirmation and resolves its
// save/discard/cancel decision before the editor's non-interactive draft save.
export function useNavigationGuard(priority: number, check: NavigationGuard) {
  const history = useHistory();
  const latest = useRef(check);
  latest.current = check;

  useEffect(() => {
    let coordinator = coordinators.get(history);
    if (!coordinator) {
      coordinator = createCoordinator(history);
      coordinators.set(history, coordinator);
    }
    return coordinator.register({ priority, check: (attempt) => latest.current(attempt) });
  }, [history, priority]);
}
