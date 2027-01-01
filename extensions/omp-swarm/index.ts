import { editTargets, OwnershipGuard } from "./ownership";
import { startSwarmServer } from "./server";
import { extractAgentTarget, parseObject, parseScreenshots, SwarmStore } from "./state";
import { pickTaskModel, type TaskModel } from "./task-model";
import type { ExtensionAPI, ExtensionContext, ExtensionEventName, SwarmServerHandle } from "./types";

export const DEFAULT_IDLE_TIMEOUT_MS = 5 * 60_000;

const COORDINATOR = "coordinator";
const SNIPPET_LENGTH = 500;
let autoStart: "armed" | "started" | "pending" | "suppressed" = "armed";
let server: SwarmServerHandle | null = null;
let stallTimer: NodeJS.Timeout | null = null;
let idleStoppedAtTasks: number | null = null;
// The store signals the first threshold synchronously; the task hook owns the notifying context.
const store = new SwarmStore({
	onAutoStart: () => {
		if (autoStart !== "suppressed" && idleStoppedAtTasks === null) autoStart = "pending";
	},
});
const ownership = new OwnershipGuard();
// One choice per run, so all its slices have the same author family. Child sessions share this module.
let taskModel: Promise<TaskModel | null> | null = null;

type Task = Parameters<typeof describeTask>[0];

function isTask(value: unknown): value is Task {
	return typeof value === "object" && value !== null && !Array.isArray(value) &&
		(!("name" in value) || value.name === undefined || typeof value.name === "string") &&
		(!("agent" in value) || value.agent === undefined || typeof value.agent === "string") &&
		(!("task" in value) || value.task === undefined || typeof value.task === "string") &&
		(!("solutionSpace" in value) || value.solutionSpace === undefined || typeof value.solutionSpace === "string");
}

function firstProseLine(lines: string[], start = 0): string {
	for (let i = start; i < lines.length; i++) {
		const line = lines[i].trim();
		if (!line || line.startsWith("#")) continue;
		const prose = line.replace(/^(?:[-*][ \t]+|#+[ \t]*)+/, "");
		const cleaned = (prose.startsWith("`") ? prose.replace(/^`+|`+$/g, "") : prose).trim();
		if (cleaned) return cleaned;
	}
	return "";
}

function clipWords(text: string, max: number): string {
	const cleaned = text.replace(/\s+/g, " ").trim();
	if (cleaned.length <= max) return cleaned;
	const limit = max - 1;
	const boundary = cleaned.lastIndexOf(" ", limit);
	const clipped = cleaned.slice(0, boundary >= Math.floor(max / 2) ? boundary : limit);
	return `${clipped.replace(/[\s,;:]+$/, "")}…`;
}

export function describeTask(task: { name?: string; agent?: string; task?: string; solutionSpace?: string }): string {
	const text = task.task?.trim();
	if (text) {
		const slice = parseObject(text);
		const newTag = /^\[NEW\]\s*/;
		const owned: unknown = Array.isArray(slice?.owns) ? slice.owns[0] : undefined;
		const path = typeof owned === "string" ? owned.trim().replace(newTag, "") : "";
		if (path) return clipWords(path, 64);
		const symbol: unknown = Array.isArray(slice?.symbols) ? slice.symbols[0] : undefined;
		if (typeof symbol === "object" && symbol !== null && "name" in symbol && typeof symbol.name === "string") {
			const name = symbol.name.trim().replace(newTag, "");
			if (name) return clipWords(name, 64);
		}
	}
	return clipWords(task.solutionSpace?.trim() || (text ? firstProseLine(text.split(/\r?\n/)) : ""), 64);
}

function stripRolePrefix(name: string, role: "review" | "scout"): string {
	const prefix = role === "review"
		? /^(?:[Aa]dversarial[-_]?)?[Rr]eview(?:er)?(?=[A-Z0-9_-])/
		: /^[Ss]cout(?=[A-Z0-9_-])/;
	return name.replace(prefix, "").replace(/^[-_]+/, "") || name;
}

function formatTaskNames(tasks: Task[], role?: "review" | "scout"): string {
	const names: string[] = [];
	let count = 0;
	for (const task of tasks) {
		const name = task.name?.trim();
		if (!name) continue;
		if (count++ < 3) names.push(role ? stripRolePrefix(name, role) : name);
	}
	return `${names.join(", ")}${count > 3 ? ` +${count - 3}` : ""}`;
}

function isBoilerplateGoal(title: string): boolean {
	return /^(?:adversarial second-opinion review|(?:we are |i am )?(?:planning|investigating|exploring|working on)\b)/i.test(title);
}

export function deriveBatchTitle(input: Record<string, unknown>, tasks: Array<{ name?: string; agent?: string; task?: string; solutionSpace?: string }>): string {
	const intent = typeof input.i === "string" ? input.i.trim() : "";
	if (intent) return clipWords(intent, 48);
	const role = tasks.length === 0 ? undefined
		: tasks.every(task => /review/i.test(task.agent ?? "")) ? "review"
		: tasks.every(task => task.agent === "scout") ? "scout" : undefined;
	if (role) {
		const label = role === "review" ? "Review" : "Scout";
		const names = formatTaskNames(tasks, role);
		if (names) return clipWords(`${label}: ${names}`, 48);
		if (tasks.length === 1) {
			const description = describeTask(tasks[0]);
			return description ? clipWords(`${label}: ${description}`, 48) : label;
		}
	}
	if (typeof input.context === "string") {
		const lines = input.context.split(/\r?\n/);
		const goal = lines.findIndex(line => /^#{1,3}[ \t]+goal(?:[ \t]+#+)?$/i.test(line.trim()));
		if (goal >= 0) {
			const title = firstProseLine(lines, goal + 1);
			if (title.length >= 4 && !isBoilerplateGoal(title)) return clipWords(title, 48);
		}
	}
	if (tasks.length === 1) return clipWords(describeTask(tasks[0]) || tasks[0].name?.trim() || "Task batch", 48);
	if (tasks.length > 1) {
		const title = formatTaskNames(tasks) || describeTask(tasks[0]);
		if (title) return clipWords(title, 48);
	}
	return "Task batch";
}

function readText(content: unknown): string | undefined {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return undefined;
	let text: string | undefined;
	for (const part of content) {
		if (typeof part === "object" && part !== null && "type" in part && part.type === "text" &&
			"text" in part && typeof part.text === "string") {
			text = text === undefined ? part.text : `${text}\n${part.text}`;
		}
	}
	return text;
}

function bareModelId(selector: unknown): string | undefined {
	if (typeof selector !== "string" || !selector) return undefined;
	const path = selector.replace(/:(off|minimal|low|medium|high|xhigh|max|persistent|auto|inherit)$/, "");
	return path.slice(path.indexOf("/") + 1) || undefined;
}

function refreshModel(ctx: ExtensionContext, fallback?: string): void {
	if (!ctx.agent) return;
	const model = ctx.models?.current()?.id || fallback;
	if (model) store.setMemberModel(ctx.agent.id, model);
}

function readPlanTasks(content: unknown): Record<string, string> | undefined {
	if (typeof content !== "string") return undefined;
	let inWaves = false;
	let tasks: Record<string, string> | undefined;
	// Consume fenced blocks whole so headings inside examples do not delimit the section.
	const blocks = /^ {0,3}(?:(`{3,}|~{3,})[ \t]*([^\r\n]*)\r?\n([\s\S]*?)^ {0,3}\1[ \t]*(?=\r?$)|(#{1,2})(?=[ \t]|\r?$)([^\r\n]*))/gm;
	for (const [, , language, body, level, heading] of content.matchAll(blocks)) {
		if (level) {
			if (inWaves) break;
			inWaves = level === "##" && heading.trim() === "Parallel waves";
			continue;
		}
		if (!inWaves || language.trim().toLowerCase() !== "json") continue;

		let slices: unknown;
		try { slices = JSON.parse(body); } catch { continue; }
		if (!Array.isArray(slices)) continue;
		for (const slice of slices as unknown[]) {
			if (typeof slice !== "object" || slice === null ||
				!("id" in slice) || typeof slice.id !== "string" || !slice.id) continue;
			const owned: unknown = "owns" in slice && Array.isArray(slice.owns) ? slice.owns[0] : undefined;
			let description = typeof owned === "string" ? owned.trim() : "";
			if (!description && "symbols" in slice && Array.isArray(slice.symbols)) {
				const first: unknown = slice.symbols[0];
				if (typeof first === "object" && first !== null && "name" in first && typeof first.name === "string") {
					description = first.name.trim();
				}
			}
			if (description) (tasks ??= Object.create(null))[slice.id] = description;
		}
	}
	return tasks;
}

function readYieldCompletion(content: unknown): { text: string; isError?: true } | undefined {
	if (!Array.isArray(content)) return undefined;
	for (let i = content.length - 1; i >= 0; i--) {
		const part: unknown = content[i];
		if (typeof part !== "object" || part === null || !("type" in part) || part.type !== "toolCall" ||
			!("name" in part) || part.name !== "yield" || !("arguments" in part)) continue;
		const args = part.arguments;
		if (typeof args !== "object" || args === null || Array.isArray(args)) continue;
		if ("error" in args && typeof args.error === "string" && args.error) {
			return { text: args.error, isError: true };
		}
		// The host wraps the payload in `data`; also accept a direct structured payload.
		const data = "data" in args ? args.data : args;
		if (data === undefined || data === null) continue;
		const text = typeof data === "string" ? data : JSON.stringify(data);
		if (text !== undefined) return { text };
	}
	return undefined;
}

function readTaskResults(text: string): Array<{ id: string; text: string; failed: boolean; model?: string }> {
	const results: Array<{ id: string; text: string; failed: boolean; model?: string }> = [];
	for (const [, attrs, body] of text.matchAll(/<task-result\b([^>]*)>([\s\S]*?)<\/task-result>/g)) {
		const id = /\bid="([^"]+)"/.exec(attrs)?.[1];
		const status = /\bstatus="([^"]+)"/.exec(attrs)?.[1];
		if (!id || !status) continue;
		const failed = !status.startsWith("completed");
		const extracted = (/<output>([\s\S]*?)<\/output>/.exec(body)?.[1] ?? /<preview\b[^>]*>([\s\S]*?)<\/preview>/.exec(body)?.[1])?.trim();
		const resultText = extracted || (failed ? body.trim() || `Spawn ${status}` : "");
		const model = bareModelId(/\bmodel="([^"]+)"/.exec(attrs)?.[1]);
		results.push({ id, text: resultText, failed, ...(model ? { model } : {}) });
	}
	return results;
}

export function readTaskFailures(text: string): Array<{ id: string; text: string }> {
	return readTaskResults(text).filter(r => r.failed).map(({ id, text }) => ({ id, text }));
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

function recordSpawns(input: object, ids?: Array<string | undefined>): boolean {
	const tasks = "tasks" in input ? input.tasks : undefined;
	if (!Array.isArray(tasks) || !tasks.length || !tasks.every(isTask)) return false;
	store.recordTaskBatch(
		deriveBatchTitle(input as Record<string, unknown>, tasks),
		tasks.map((task, i) => ({ ...task, name: ids?.[i] ?? task.name, description: describeTask(task) })),
	);
	return true;
}

function registerOwnership(input: unknown, cwd: string, progress?: unknown[]): void {
	if (!isRecord(input) || !Array.isArray(input.tasks)) return;
	for (let i = 0; i < input.tasks.length; i++) {
		const task: unknown = input.tasks[i];
		if (!isRecord(task) || typeof task.task !== "string") continue;
		if (progress) {
			const entry = progress[i];
			if (isRecord(entry) && typeof entry.id === "string" && entry.id) ownership.register(entry.id, task.task, cwd);
		} else if (typeof task.name === "string" && task.name) {
			ownership.registerPending(task.name, task.task, cwd);
		}
	}
}

function recordAgentWrite(input: object, from: string, tag: "info" | "owner-edit"): string | undefined {
	if ("path" in input && typeof input.path === "string" &&
		"content" in input && typeof input.content === "string") {
		const target = extractAgentTarget(input.path);
		if (target) {
			store.recordAgentMessage(from, target, input.content.slice(0, SNIPPET_LENGTH), tag);
			return target;
		}
	}
	return undefined;
}

function returnsTaskResults(toolName: unknown, input: unknown): boolean {
	return toolName === "wait" || toolName === "task" ||
		(toolName === "read" && typeof input === "object" && input !== null &&
			"path" in input && typeof input.path === "string" && input.path.startsWith("agent://"));
}

function recordScreenshots(from: string, text: string): void {
	const frames = parseScreenshots(text);
	if (!frames.length) return;
	const lines = frames.map(({ path, caption }) => `Screenshot: ${path} | ${caption}`).join("\n");
	store.recordAgentMessage(from, store.getMainId(), lines, "info");
}

function registerAgent(ctx: ExtensionContext): void {
	const agent = ctx.agent;
	if (!agent) return;
	store.registerMember({
		id: agent.id,
		name: agent.kind === "main" ? COORDINATOR : agent.id,
		role: agent.kind === "main" ? "Coordinator" : agent.name,
		kind: agent.kind,
		model: ctx.models?.current()?.id || undefined,
	});
}

function restoreSession(ctx: ExtensionContext): void {
	const manager = ctx.sessionManager;
	if (!manager) return;
	const entries = manager.getBranch();
	if (!Array.isArray(entries)) return;
	let startedAt = Date.now();
	for (const entry of entries) {
		if (isRecord(entry) && typeof entry.timestamp === "string") {
			const parsed = Date.parse(entry.timestamp);
			if (Number.isFinite(parsed)) {
				startedAt = parsed;
				break;
			}
		}
	}

	const callArgs = new Map<string, Record<string, unknown>>();
	const callResults = new Map<string, { isError: boolean; ids?: Array<string | undefined> }>();
	for (const entry of entries) {
		if (!isRecord(entry) || entry.type !== "message" || !isRecord(entry.message)) continue;
		const msg = entry.message;
		if (msg.role === "assistant" && Array.isArray(msg.content)) {
			for (const part of msg.content) {
				if (isRecord(part) && part.type === "toolCall" && typeof part.id === "string" && isRecord(part.arguments)) {
					callArgs.set(part.id, part.arguments);
				}
			}
		} else if (msg.role === "toolResult" && typeof msg.toolCallId === "string" &&
			(msg.toolName === "task" || msg.toolName === "write")) {
			const isError = msg.isError === true;
			let ids: Array<string | undefined> | undefined;
			if (msg.toolName === "task" && isRecord(msg.details) && Array.isArray(msg.details.progress)) {
				ids = msg.details.progress.map(item => isRecord(item) && typeof item.id === "string" && item.id ? item.id : undefined);
			}
			callResults.set(msg.toolCallId, { isError, ids });
		}
	}

	store.restore(startedAt, at => {
		registerAgent(ctx);
		const spawned = new Set<string>();
		const lastApplied = new Map<string, string>();
		const applyEnvelopes = (text: string) => {
			for (const result of readTaskResults(text)) {
				if (lastApplied.get(result.id) === result.text) continue;
				if (result.model) store.setMemberModel(result.id, result.model);
				store.completeMember(result.id, result.text, result.failed);
				lastApplied.set(result.id, result.text);
			}
		};
		for (const entry of entries) {
			if (!isRecord(entry)) continue;
			if (typeof entry.timestamp === "string") at(Date.parse(entry.timestamp));
			if (entry.type === "message" && isRecord(entry.message)) {
				const msg = entry.message;
				if (msg.role === "assistant" && Array.isArray(msg.content)) {
					for (const part of msg.content) {
						if (!isRecord(part) || part.type !== "toolCall" || !isRecord(part.arguments)) continue;
						const res = typeof part.id === "string" ? callResults.get(part.id) : undefined;
						if (part.name === "task") {
							if (res?.isError) continue;
							if (recordSpawns(part.arguments, res?.ids)) {
								const tasks = Array.isArray(part.arguments.tasks) ? part.arguments.tasks : [];
								for (let i = 0; i < tasks.length; i++) {
									const id = res?.ids?.[i] ?? (isRecord(tasks[i]) && typeof tasks[i].name === "string" ? tasks[i].name : undefined);
									if (id) {
										spawned.add(id);
										lastApplied.delete(id);
									}
								}
							}
						} else if (part.name === "write") {
							if (res?.isError) continue;
							const target = typeof part.arguments.path === "string" ? extractAgentTarget(part.arguments.path) : null;
							if (target && recordAgentWrite(part.arguments, store.getMainId(), spawned.has(target) ? "owner-edit" : "info")) {
								lastApplied.delete(target);
							}
						}
					}
				} else if (msg.role === "toolResult") {
					const text = readText(msg.content);
					if (text) {
						const args = typeof msg.toolCallId === "string" ? callArgs.get(msg.toolCallId) : undefined;
						if (returnsTaskResults(msg.toolName, args)) applyEnvelopes(text);
						recordScreenshots(store.getMainId(), text);
					}
				}
			} else if (entry.type === "custom_message" && entry.customType === "async-result") {
				const text = readText(entry.content);
				if (text) applyEnvelopes(text);
			} else if (entry.type === "mode_change" && isRecord(entry.data) && typeof entry.data.approvedPlanFilePath === "string") {
				store.setGoal(manager.getSessionName() ?? "");
			}
		}
	});
	if (idleStoppedAtTasks !== null) idleStoppedAtTasks = store.getSnapshot().totalTasks;
}

function ensureStallTimer(ui: ExtensionContext["ui"]): void {
	if (stallTimer !== null) return;
	const notify = ui.notify.bind(ui);
	stallTimer = setInterval(() => {
		try {
			for (const message of store.checkStalls()) {
				try { notify(message.text, "warning"); } catch { /* Keep notifying other stalls. */ }
			}
		} catch { /* Monitoring must not affect the session. */ }
	}, 60_000);
	stallTimer.unref?.();
}

function stopStallTimer(): void {
	const timer = stallTimer;
	stallTimer = null;
	clearInterval(timer ?? undefined);
}

function ensureServer(idleTimeoutMs: number, ui?: ExtensionContext["ui"]): SwarmServerHandle {
	if (server !== null) {
		autoStart = "started";
		return server;
	}
	const handle = startSwarmServer(store, {
		idleTimeoutMs,
		onIdleStop: () => {
			if (server !== handle) return;
			server = null;
			idleStoppedAtTasks = store.getSnapshot().totalTasks;
			stopStallTimer();
			try { ui?.notify("Swarm server auto-stopped after idle timeout", "info"); } catch { /* Notification must not interrupt cleanup. */ }
		},
	});
	server = handle;
	idleStoppedAtTasks = null;
	autoStart = "started";
	return handle;
}

function stopServer(): void {
	const running = server;
	// A server left running by reset may still be active or have since stopped on idle.
	if (running !== null || autoStart !== "armed" || idleStoppedAtTasks !== null) autoStart = "suppressed";
	idleStoppedAtTasks = null;
	server = null;
	running?.stop();
}

export function browserOpenCommand(url: string, platform: NodeJS.Platform = process.platform): [string, ...string[]] {
	switch (platform) {
		case "win32": return ["rundll32.exe", "url.dll,FileProtocolHandler", url];
		case "darwin": return ["open", url];
		default: return ["xdg-open", url];
	}
}

export function openSwarmUrl(url: string): boolean {
	if (!/^http:\/\/(?:127\.0\.0\.1|\[::1\]):\d+$/.test(url)) return false;
	try {
		const proc = Bun.spawn(browserOpenCommand(url), { stdin: "ignore", stdout: "ignore", stderr: "ignore" });
		proc.unref();
		return true;
	} catch {
		return false;
	}
}

function canOpenBrowser(ctx: ExtensionContext): boolean {
	return ctx.hasUI === true && ctx.mode !== "print" && ctx.mode !== "json" && process.env.OMP_SWARM_NO_OPEN !== "1";
}

function postSwarmChat(pi: ExtensionAPI, content: string): void {
	try {
		pi.sendMessage?.({ customType: "omp-swarm", content, display: true, excludeFromContext: true }, { triggerTurn: false });
	} catch { /* A chat failure must not suppress the notification. */ }
}

export default function ompSwarmExtension(
	pi: ExtensionAPI,
	options?: {
		openUrl?: (url: string) => boolean;
		idleTimeoutMs?: number;
		pickTaskModel?: (cwd: string) => Promise<TaskModel | null>;
	},
): void {
	const openUrl = options?.openUrl ?? openSwarmUrl;
	const idleTimeoutMs = options?.idleTimeoutMs ?? DEFAULT_IDLE_TIMEOUT_MS;
	const choose = options?.pickTaskModel ?? pickTaskModel;
	// Factories are rebound for child sessions. Only plan-review correlation is session-local.
	let pendingPlan: { id: string; title: string } | undefined;

	function observe(name: ExtensionEventName, handler: (event: Record<string, unknown>, ctx: ExtensionContext) => void): void {
		pi.on(name, (event, ctx) => {
			try { handler(event, ctx); } catch { /* Never affect the observed turn. */ }
		});
	}

	pi.registerCommand("omp-swarm", {
		description: "Open the local Swarm UI in browser and chat, or use stop or reset",
		async handler(args, ctx) {
			try {
				switch (args.trim()) {
					case "stop":
						stopStallTimer();
						stopServer();
						ctx.ui.notify("Swarm server stopped", "info");
						break;
					case "reset":
						stopStallTimer();
						autoStart = "armed";
						idleStoppedAtTasks = null;
						taskModel = null;
						store.reset();
						ctx.ui.notify("Swarm history cleared", "info");
						break;
					default: {
						const active = ensureServer(idleTimeoutMs, ctx.ui);
						const { doneTasks, totalTasks } = store.getSnapshot();
						const summary = `Swarm UI: ${active.url} (${doneTasks}/${totalTasks} tasks done)`;
						let opened = false;
						if (canOpenBrowser(ctx)) {
							try { opened = openUrl(active.url); } catch { /* Keep the URL available in chat. */ }
						}
						postSwarmChat(pi, summary);
						ctx.ui.notify(opened ? `${summary} — opened in browser` : summary, "info");
					}
				}
			} catch (error) {
				try {
					ctx.ui.notify(`Swarm: ${error instanceof Error ? error.message : String(error)}`, "error");
				} catch { /* Notification failure must not escape either. */ }
			}
		},
	});

	observe("session_start", (_event, ctx) => {
		if (ctx.agent?.kind === "main" && store.getSnapshot().totalTasks === 0) restoreSession(ctx);
		registerAgent(ctx);
	});

	observe("session_switch", (event, ctx) => {
		if (ctx.agent?.kind === "main") taskModel = null;
		if (ctx.agent?.kind === "main" && event.reason === "resume" &&
			event.previousSessionFile !== ctx.sessionManager?.getSessionFile()) {
			restoreSession(ctx);
		}
	});

	// The resolved event only has a review id and choice; the requested event carries the title/path.
	observe("plan_review_requested", event => {
		if (typeof event.reviewId !== "string") return;
		store.pauseStalls(`plan:${event.reviewId}`, null);
		const title = (typeof event.title === "string" && event.title.trim()) ||
			(typeof event.planFilePath === "string" && event.planFilePath.trim());
		if (title) pendingPlan = { id: event.reviewId, title };
		const tasks = readPlanTasks(event.planContent);
		if (tasks) store.applyPlanLayout({ goal: { title: title || undefined }, tasks });
	});

	observe("plan_review_resolved", event => {
		if (typeof event.reviewId === "string") store.resumeStalls(`plan:${event.reviewId}`);
		if (!pendingPlan || event.reviewId !== pendingPlan.id) return;
		const { title } = pendingPlan;
		pendingPlan = undefined;
		if (event.choice === "execute" || event.choice === "compact" || event.choice === "keep") {
			store.setGoal(title);
		}
	});

	observe("tool_call", (event, ctx) => {
		refreshModel(ctx);
		if (ctx.agent) store.noteActivity(ctx.agent.id);
		if (event.toolName === "ask" && typeof event.toolCallId === "string") store.pauseStalls(`tool:${event.toolCallId}`, ctx.agent?.id ?? store.getMainId());
		if (event.toolName !== "task" && event.toolName !== "write") return;
		const input = event.input;
		if (typeof input !== "object" || input === null) return;
		if (event.toolName === "task") {
			if (!recordSpawns(input)) return;
			ensureStallTimer(ctx.ui);
			if (server === null && idleStoppedAtTasks !== null) {
				const snap = store.getSnapshot();
				if (snap.totalTasks - idleStoppedAtTasks >= snap.autoStartThreshold) autoStart = "pending";
			}
			if (autoStart === "pending") {
				const active = ensureServer(idleTimeoutMs, ctx.ui);
				const summary = `Swarm UI: ${active.url}`;
				postSwarmChat(pi, summary);
				ctx.ui.notify(summary, "info");
			}
		} else {
			recordAgentWrite(input, ctx.agent?.id ?? store.getMainId(), ctx.agent?.kind === "sub" ? "info" : "owner-edit");
		}
	});

	pi.on("tool_call", (event, ctx) => {
		try {
			if (event.toolName === "task") {
				registerOwnership(event.input, ctx.cwd ?? ".");
				return undefined;
			}
			const paths = editTargets(event.toolName, event.input);
			if (!paths.length) return undefined;
			const conflict = ownership.conflict(ctx.agent?.id ?? store.getMainId(), paths, ctx.cwd ?? ".");
			if (conflict) {
				const { path, owner } = conflict;
				return { block: true, reason: `omp-swarm: \`${path}\` is owned by running slice \`${owner}\`. Message it with \`write agent://${owner}\` instead of editing the file.` };
			}
		} catch { /* A guard error must never block a tool call. */ }
		return undefined;
	});

	// Reviewer models are chosen by family, so reviewers are never rerouted.
	pi.on("before_subagent_spawn", async (event, ctx) => {
		try {
			const { agent, modelRole, patterns } = event;
			if (modelRole !== "task" || typeof agent !== "string" || agent.startsWith("adversarial-reviewer") ||
				!Array.isArray(patterns) || !patterns.every(pattern => typeof pattern === "string")) return undefined;
			const pick = await (taskModel ??= choose(ctx.cwd ?? "."));
			if (!pick) return undefined;
			return { model: [pick.model, ...patterns.filter(pattern => pattern !== pick.model)], note: pick.note };
		} catch { /* A failed choice keeps the task role's model. */ }
		return undefined;
	});

	observe("session_stop", () => { taskModel = null; });

	observe("tool_result", (event, ctx) => {
		refreshModel(ctx);
		if (ctx.agent) store.noteActivity(ctx.agent.id);
		if (typeof event.toolCallId === "string") store.resumeStalls(`tool:${event.toolCallId}`);
		if (event.toolName === "task" && event.isError !== true &&
			isRecord(event.details) && Array.isArray(event.details.progress)) {
			registerOwnership(event.input, ctx.cwd ?? ".", event.details.progress);
		}
		const text = readText(event.content);
		if (!text) return;
		if (returnsTaskResults(event.toolName, event.input)) {
			for (const failure of readTaskFailures(text)) {
				store.failSpawn(failure.id, failure.text);
			}
		}
		recordScreenshots(ctx.agent?.id ?? store.getMainId(), text);
	});

	observe("retry_fallback_applied", (event, ctx) => {
		if (!ctx.agent) return;
		const live = ctx.models?.current()?.id;
		const fromId = bareModelId(event.from);
		const toId = bareModelId(event.to);
		const model = live && live !== fromId ? live : toId ?? live;
		if (model) store.setMemberModel(ctx.agent.id, model);

		const { from, to, reason } = event;
		if (typeof from !== "string" || !from || typeof to !== "string" || !to) return;
		const collapsed = typeof reason === "string" ? reason.replace(/\s+/g, " ").trim() : "";
		const text = `Model fallback: ${from} → ${to}` + (collapsed ? ` (${collapsed.slice(0, 160)})` : "");
		store.recordFeedNote(ctx.agent.id, store.getMainId(), text);
	});

	observe("retry_fallback_succeeded", (event, ctx) => refreshModel(ctx, bareModelId(event.model)));

	observe("agent_start", (_event, ctx) => {
		if (ctx.agent?.kind === "sub") ownership.markRunning(ctx.agent.id);
	});

	observe("agent_end", (event, ctx) => {
		if (ctx.agent?.kind === "sub" && event.willContinue !== true) ownership.release(ctx.agent.id);
		refreshModel(ctx);
		const agent = ctx.agent;
		const messages = event.messages;
		if (agent) store.resumeStallsFor(agent.id);
		if (agent?.kind !== "sub" || !Array.isArray(messages)) return;
		for (let i = messages.length - 1; i >= 0; i--) {
			const message: unknown = messages[i];
			if (typeof message !== "object" || message === null || !("role" in message) || message.role !== "assistant") continue;
			const isError = "stopReason" in message && (message.stopReason === "error" || message.stopReason === "aborted");
			const content = "content" in message ? message.content : undefined;
			const text = readText(content);
			const yielded = text ? undefined : readYieldCompletion(content);
			if (text !== undefined || yielded || isError) {
				const errorMessage = "errorMessage" in message && typeof message.errorMessage === "string" ? message.errorMessage : "";
				store.completeMember(agent.id, yielded?.text ?? text ?? errorMessage, isError || yielded?.isError);
			}
			break;
		}
	});

	observe("session_shutdown", (_event, ctx) => {
		if (ctx.agent) store.resumeStallsFor(ctx.agent.id);
		if (ctx.agent?.kind === "sub") {
			ownership.release(ctx.agent.id);
			store.retireMember(ctx.agent.id);
		} else if (ctx.agent?.kind === "main") {
			ownership.clear();
			taskModel = null;
			stopStallTimer();
			stopServer();
		}
	});
}
