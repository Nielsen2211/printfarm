// Setup wizard step "Working hours" (shown when the print queue is chosen).
import "./lang/da/queue.js";
import { registerSetupStep } from "./setup.js";
import { api } from "./ui.js";
import { dayForm } from "./queue-common.js";

registerSetupStep({
  id: "queue-day", order: 40,
  when: (draft) => draft.modules.queue,
  title: "When are you at the printers?",
  lead: "Then the queue can pick prints that are done when someone is there. E.g. a long print at closing time that is ready the next morning.",
  render(el, draft) {
    if (!draft.queueDay) {
      draft.queueDay = { mode: draft.modules.rounds ? "rounds" : "continuous", awake_from: "07:00", awake_to: "23:00",
        rounds: ["07:30", "12:00", "16:30", "22:00"].map((time) => ({ time, days: [0, 1, 2, 3, 4, 5, 6] })) };
      api("/api/queue/status").then((s) => { if (!draft.queueDayLoaded) { draft.queueDayLoaded = true; Object.assign(draft.queueDay, s.schedule); form.redraw?.(); } }).catch(() => {});
    }
    let form = dayForm(el, draft.queueDay, { rounds: true });
    form.redraw = () => { form = Object.assign(dayForm(el, draft.queueDay, { rounds: true }), { redraw: form.redraw }); };
    return {
      canSkip: true,
      save: async () => { form.sync(); await api("/api/queue/settings", { method: "PUT", body: { schedule: draft.queueDay } }); },
    };
  },
});
