// Who is logged in: the owner (also when login is off) or someone the owner added with a role.
// auth.js fills it from /api/auth/status. The server decides what each role may do (app/auth/roles.py);
// the browser only hides what the person can't use anyway.
export const me = { role: "owner", username: "" };

export const isOwner = () => me.role === "owner";
/** Operators and owners: start and stop prints, clear plates, the queue, files and spools. */
export const canRun = () => me.role === "owner" || me.role === "operator";

export function setMe(status) {
  me.role = status.role || "owner";
  me.username = status.username || "";
  for (const r of ["owner", "operator", "viewer"]) document.body.classList.toggle(`role-${r}`, me.role === r && r !== "owner");
}
