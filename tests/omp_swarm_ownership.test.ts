import { describe, expect, test } from "bun:test";
import { resolve } from "node:path";
import type { ExtensionCommand, ExtensionContext, ExtensionHandler } from "../extensions/omp-swarm/types";

const EXT = "../extensions/omp-swarm/index";
type Block = { block: true; reason: string };

async function sessions() {
	const { default: ompSwarmExtension } = await import(EXT);
	const bind = (kind: "main" | "sub", id: string) => {
		const handlers = new Map<string, ExtensionHandler[]>();
		const commands = new Map<string, ExtensionCommand>();
		ompSwarmExtension({
			on: (event: string, handler: ExtensionHandler) => handlers.set(event, [...(handlers.get(event) ?? []), handler]),
			registerCommand: (name: string, command: ExtensionCommand) => commands.set(name, command),
		});
		const ctx: ExtensionContext = {
			cwd: ".",
			agent: { kind, id, name: kind === "main" ? "main" : "synth", depth: kind === "main" ? 0 : 1 },
			ui: { notify: () => {} },
		};
		const emit = async (event: string, payload: Record<string, unknown>) => {
			const results: unknown[] = [];
			for (const handler of handlers.get(event) ?? []) results.push(await handler({ type: event, ...payload }, ctx));
			return results.find(result => (result as Block | undefined)?.block === true) as Block | undefined;
		};
		return {
			emit,
			reset: () => commands.get("omp-swarm")!.handler("reset", ctx as never),
			start: () => emit("agent_start", {}),
			write: (path: string) => emit("tool_call", { toolName: "write", toolCallId: "w", input: { path, content: "x" } }),
			edit: (input: unknown) => emit("tool_call", { toolName: "edit", toolCallId: "e", input }),
		};
	};
	const main = bind("main", "main");
	await main.reset();
	await main.emit("session_start", {});
	const spawn = async (tasks: Array<{ name: string; task: string }>, ids?: string[]) => {
		const input = { context: "c", tasks: tasks.map(task => ({ agent: "synth", ...task })) };
		await main.emit("tool_call", { toolName: "task", toolCallId: "t", input });
		await main.emit("tool_result", {
			toolName: "task", toolCallId: "t", input, isError: false, content: [{ type: "text", text: "Spawned" }],
			details: { progress: (ids ?? tasks.map(task => task.name)).map(id => ({ id })) },
		});
	};
	return { main, bind, spawn };
}

const slice = (id: string, ...owns: string[]) => ({ name: id, task: JSON.stringify({ id, agent: "synth", owns }) });

describe("OwnershipGuard", () => {
	test("OwnershipGuard blocks edits to a running slice's files", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([slice("G1", "src/a.ts", "[NEW] src/lib"), slice("G2", "src/b.ts")]);
			const [g1, g2] = [bind("sub", "G1"), bind("sub", "G2")];
			await g1.start();
			await g2.start();

			const blocked = await g2.write("./src/a.ts");
			expect(blocked?.reason).toContain("`G1`");
			expect(blocked?.reason).toContain("agent://G1");
			expect(await g2.write(resolve("src/a.ts"))).toBeDefined();
			expect(await g2.write("src/lib/deep/x.ts")).toBeDefined();
			expect(await g2.edit({ input: "[src/b.ts#1A2B]\nCUT 1.=1\n[src/a.ts#3C4D]\nPUT 1.=1:\n+x" })).toBeDefined();
			expect(await g2.edit({ input: "[src/b.ts#1A2B]\nMV \"src/a.ts\"" })).toBeDefined();
			expect(await g2.edit({ input: "", paths: ["src/b.ts", "src/a.ts"] })).toBeDefined();
			expect(await main.write("src/a.ts")).toBeDefined();
			expect(await g1.write("src/a.ts")).toBeUndefined();
			expect(await g2.write("src/b.ts")).toBeUndefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard follows the owner's run state", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([slice("R1", "src/a.ts")]);
			const owner = bind("sub", "R1");
			expect(await main.write("src/a.ts")).toBeUndefined();
			await owner.start();
			expect(await main.write("src/a.ts")).toBeDefined();
			await owner.emit("agent_end", { messages: [] });
			expect(await main.write("src/a.ts")).toBeUndefined();
			await owner.start();
			expect(await main.write("src/a.ts")).toBeDefined();
			await owner.emit("session_shutdown", {});
			expect(await main.write("src/a.ts")).toBeUndefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard keeps files owned while the owner is paused", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([slice("P1", "src/a.ts")]);
			const owner = bind("sub", "P1");
			await owner.emit("tool_call", { toolName: "read", toolCallId: "r", input: { path: "AGENTS.md" } });
			await owner.start();
			await owner.emit("agent_end", { messages: [], willContinue: true });
			expect(await main.write("src/a.ts")).toBeDefined();
			await owner.emit("agent_end", { messages: [] });
			expect(await main.write("src/a.ts")).toBeUndefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard matches owned globs like the post-wave check", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([
				slice("W1", "[NEW] art/fig-*.svg", "[NEW] app/[id]-?.ts", "gen/**"),
				slice("W2", "[NEW] art/map-*.svg"),
			]);
			const [w1, w2] = [bind("sub", "W1"), bind("sub", "W2")];
			await w1.start();
			await w2.start();
			for (const path of ["art/fig-1.svg", "./art/fig-x/y.svg", resolve("art/fig-2.svg"), "app/[id]-1.ts", "gen/a/b.txt"]) {
				expect((await w2.write(path))?.reason).toContain("`W1`");
				expect(await w1.write(path)).toBeUndefined();
			}
			expect((await w1.write("art/map-1.svg"))?.reason).toContain("`W2`");
			for (const path of ["art/note.svg", "art/fig-1.svg.bak", "app/i-1.ts", "app/[id]-12.ts", "app/[id]-1.ts/x", "generated.txt"]) {
				expect(await main.write(path)).toBeUndefined();
			}
			if (process.platform === "win32") expect(await main.write("ART/FIG-1.SVG")).toBeDefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard reads renamed agents, retries and fenced slices", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			const retry = slice("N1", "src/a.ts");
			const fenced = slice("N2", "src/b.ts");
			await spawn(
				[{ ...retry, task: `${retry.task}\nRETRY: missing } brace` }, { ...fenced, task: `Slice:\n\`\`\`json\n${fenced.task}\n\`\`\`` }],
				["N1-2", "N2"],
			);
			await bind("sub", "N1-2").start();
			await bind("sub", "N2").start();
			expect((await main.write("src/a.ts"))?.reason).toContain("`N1-2`");
			expect((await main.write("src/b.ts"))?.reason).toContain("`N2`");
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard leaves unrelated edits alone", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([
				slice("U1", "src/a.ts", "art/*.svg", "local://x.md", "[NEW] "), slice("U2", "src/a.ts"),
				{ name: "U3", task: "not json {" },
			]);
			const [u1, u2, u3] = [bind("sub", "U1"), bind("sub", "U2"), bind("sub", "U3")];
			for (const child of [u1, u2, u3]) await child.start();
			expect(await u2.write("src/a.ts")).toBeUndefined();
			for (const path of ["src/a.tsx", "art/1.png", "local://x.md", "agent://U1", "README.md"]) {
				expect(await main.write(path)).toBeUndefined();
			}
			expect(await main.edit({ input: "[src/c.ts#1A2B]\nPUT 1.=1:\n+[src/a.ts#3C4D]" })).toBeUndefined();
			expect(await main.edit(null)).toBeUndefined();
			expect(await main.edit({ input: 7, paths: [null] })).toBeUndefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard keeps same-named agents apart before the host reports ids", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([slice("D1", "src/a.ts")]);
			const first = bind("sub", "D1");
			await first.start();
			const input = { context: "c", tasks: [{ agent: "synth", ...slice("D1", "src/b.ts") }] };
			await main.emit("tool_call", { toolName: "task", toolCallId: "t2", input });
			await bind("sub", "D1-2").start();
			expect((await main.write("src/a.ts"))?.reason).toContain("`D1`");
			expect((await first.write("src/b.ts"))?.reason).toContain("`D1-2`");
			expect(await first.write("src/a.ts")).toBeUndefined();
		} finally {
			await main.emit("session_shutdown", {});
		}
	});

	test("OwnershipGuard recognizes every path form the host accepts", async () => {
		const { main, bind, spawn } = await sessions();
		try {
			await spawn([slice("F1", "src/a.ts")]);
			await bind("sub", "F1").start();
			expect(await main.write("[src/a.ts#3C4D]")).toBeDefined();
			expect(await main.write("[src/a.ts]")).toBeDefined();
			expect(await main.edit({ path: "src/a.ts" })).toBeDefined();
			expect(await main.edit({ path: "src/b.ts", edits: [{ op: "update", rename: "src/a.ts" }] })).toBeDefined();
			for (const line of ["Add File: src/a.ts", "Update File: src/a.ts", "Delete File: src/a.ts", "Update File: src/b.ts\n*** Move to: src/a.ts"]) {
				expect(await main.edit({ input: `*** Begin Patch\n*** ${line}\n*** End Patch` })).toBeDefined();
			}
			for (const input of ["[src/a.ts#3c4d]", "  [src/a.ts]", "[src/b.ts#1A2B]\n  MV src/a.ts"]) {
				expect(await main.edit({ input })).toBeDefined();
			}
			expect(await main.edit({ input: "*** Begin Patch\n*** Update File: src/b.ts\n+*** Delete File: src/a.ts\n*** End Patch" })).toBeUndefined();
			if (process.platform === "win32") {
				const [drive, rest] = resolve("src/a.ts").split(":");
				for (const prefix of ["/", "/mnt/"]) {
					expect(await main.write(`${prefix}${drive.toLowerCase()}${rest.replaceAll("\\", "/")}`)).toBeDefined();
				}
			}
		} finally {
			await main.emit("session_shutdown", {});
		}
	});
});
