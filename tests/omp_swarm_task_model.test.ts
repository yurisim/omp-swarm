import { describe, expect, test } from "bun:test";
import type { ExtensionCommand, ExtensionContext, ExtensionHandler } from "../extensions/omp-swarm/types";

const EXT = "../extensions/omp-swarm/index";
type Pick = { model: string; note: string } | null;

async function session(pickTaskModel: (cwd: string) => Promise<Pick>) {
	const { default: ompSwarmExtension } = await import(EXT);
	const handlers = new Map<string, ExtensionHandler[]>();
	const commands = new Map<string, ExtensionCommand>();
	ompSwarmExtension({
		on: (event: string, handler: ExtensionHandler) => handlers.set(event, [...(handlers.get(event) ?? []), handler]),
		registerCommand: (name: string, command: ExtensionCommand) => commands.set(name, command),
	}, { pickTaskModel });
	const ctx: ExtensionContext = {
		cwd: ".",
		agent: { kind: "main", id: "main", name: "main", depth: 0 },
		ui: { notify: () => {} },
	};
	/** The first value any handler returned, as the host would see it. */
	const emit = async (event: string, payload: Record<string, unknown> = {}) => {
		let first: unknown;
		for (const handler of handlers.get(event) ?? []) first ??= await handler({ type: event, ...payload }, ctx);
		return first;
	};
	await commands.get("omp-swarm")!.handler("reset", ctx);
	return {
		emit,
		spawn: (agent: string, modelRole?: string) =>
			emit("before_subagent_spawn", { agent, patterns: ["p/task"], ...(modelRole ? { modelRole } : {}) }),
	};
}

const SLOW: Pick = { model: "p/slow", note: "n" };

describe("TaskModel", () => {
	test("TaskModel routes task agents to the role with more quota", async () => {
		const main = await session(async () => SLOW);
		for (const agent of ["synth", "task"]) {
			expect(await main.spawn(agent, "task")).toEqual({ model: ["p/slow", "p/task"], note: "n" });
		}
	});

	test("TaskModel leaves other spawns and unknown quota alone", async () => {
		const main = await session(async () => SLOW);
		expect(await main.spawn("adversarial-reviewer-alt", "task")).toBeUndefined();
		expect(await main.spawn("sonic", "smol")).toBeUndefined();
		expect(await main.spawn("synth")).toBeUndefined();
		const unknown = await session(async () => null);
		expect(await unknown.spawn("synth", "task")).toBeUndefined();
		const broken = await session(async () => { throw new Error("no quota"); });
		expect(await broken.spawn("synth", "task")).toBeUndefined();
	});

	test("TaskModel keeps one choice per run", async () => {
		let calls = 0;
		const main = await session(async () => (calls++, SLOW));
		await Promise.all([main.spawn("synth", "task"), main.spawn("task", "task")]);
		expect(calls).toBe(1);
		expect(await main.emit("session_stop")).toBeUndefined();
		await main.spawn("synth", "task");
		expect(calls).toBe(2);

		const picks: Pick[] = [null, SLOW];
		const unknown = await session(async () => picks.shift() ?? null);
		expect(await unknown.spawn("synth", "task")).toBeUndefined();
		expect(await unknown.spawn("synth", "task")).toBeUndefined();
		await unknown.emit("session_stop");
		expect(await unknown.spawn("synth", "task")).toBeDefined();
	});
});
