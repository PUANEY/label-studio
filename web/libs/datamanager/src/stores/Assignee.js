import { types } from "mobx-state-tree";
import { StringOrNumberID } from "./types";

// User profiles embedded in task rows are immutable snapshots. Modeling each inline profile
// as a User node creates duplicate identifier candidates when the same annotator is in
// multiple rows. Keep task-row profile snapshots independent of that user registry.
const EmbeddedUserSnapshot = types.frozen();
const embeddedUser = (value, id) => {
  const user = value && typeof value === "object" ? value : {};
  return {
    id: user.id ?? id,
    firstName: user.firstName ?? user.first_name ?? "",
    lastName: user.lastName ?? user.last_name ?? "",
    username: user.username ?? "",
    email: user.email ?? "",
    lastActivity: user.lastActivity ?? user.last_activity ?? "",
    avatar: user.avatar ?? null,
    initials: user.initials ?? "",
  };
};

export const Assignee = types
  .model("Assignee", {
    id: StringOrNumberID,
    user: EmbeddedUserSnapshot,
    review: types.maybeNull(types.enumeration(["accepted", "rejected", "fixed"])),
    reviewed: types.maybeNull(types.boolean),
    annotated: types.maybeNull(types.boolean),
  })
  .views((self) => ({
    get firstName() {
      return self.user.firstName ?? self.user.first_name ?? "";
    },
    get lastName() {
      return self.user.lastName ?? self.user.last_name ?? "";
    },
    get username() {
      return self.user.username;
    },
    get email() {
      return self.user.email;
    },
    get lastActivity() {
      return self.user.lastActivity ?? self.user.last_activity ?? "";
    },
    get avatar() {
      return self.user.avatar;
    },
    get initials() {
      return self.user.initials;
    },
    get fullName() {
      return self.user.fullName ?? [self.firstName, self.lastName].filter(Boolean).join(" ");
    },
  }))
  .preProcessSnapshot((sn) => {
    let result = sn;

    if (typeof sn === "number") {
      result = {
        id: sn,
        user: embeddedUser(null, sn),
        annotated: true,
        review: null,
        reviewed: false,
      };
    } else {
      const { user_id, user: nestedUser, annotated, review, reviewed, ...user } = sn;
      const id = user_id ?? sn.id;

      const resolvedUser = embeddedUser(nestedUser && typeof nestedUser === "object" ? nestedUser : user, id);

      result = {
        id,
        user: resolvedUser,
        annotated,
        review,
        reviewed,
      };
    }

    return result;
  });
