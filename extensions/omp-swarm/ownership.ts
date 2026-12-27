import { homedir } from "node:os";
import { resolve, sep } from "node:path";
import { parseSliceJson } from "./state";

function firstObject(text: string): string | undefined {
	const start = text.indexOf("{");
	if (start === -1) return;
	let depth = 1;
	let quoted = false;
	for (let i = start + 1; i < text.length; i++) {
		const char = text[i];
		if (quoted) {
			if (char === "\\") i++;
			else if (char === '"') quoted = false;
		} else if (char === '"') quoted = true;
		else if (char === "{") depth++;
		else if (char === "}" && --depth === 0) return text.slice(start, i + 1);
	}
}

function resolveTarget(path: string, cwd: string): string {
	if (path === "~" || path.startsWith("~/") || (sep === "\\" && path.startsWith("~\\"))) {
		path = homedir() + path.slice(1);
	}
	if (process.platform === "win32") path = path.replace(/^\/(?:mnt\/)?([a-z])\//i, "$1:/");
	const absolute = resolve(cwd, path);
	return process.platform === "win32" ? absolute.toLowerCase() : absolute;
}

function globPattern(absolute: string): RegExp {
	const pattern = absolute.replace(/\*+|\?|[\\^$.[\]{}()+|]/g, token => {
		if (token[0] === "*") return ".*";
		if (token === "?") return ".";
		return "\\" + token;
	});
	return new RegExp(`^${pattern}$`, "su");
}

function covers(paths: Array<string | RegExp> | undefined, target: string): boolean {
	return paths?.some(path => typeof path === "string"
		? target === path || target.startsWith(path.endsWith(sep) ? path : path + sep)
		: path.test(target)) ?? false;
}

function ownedPaths(task: string, cwd: string): Array<string | RegExp> | undefined {
	const slice = parseSliceJson(task) ?? parseSliceJson(firstObject(task) ?? "");
	if (!slice) return;
	const owned: Array<string | RegExp> = [];
	for (const entry of slice.owns ?? []) {
		const path = entry.trim().replace(/^\[NEW\]/, "").trimStart();
		if (!path || path.includes("://")) continue;
		const absolute = resolveTarget(path.replaceAll("\\", "/"), cwd);
		owned.push(/[*?]/.test(path) ? globPattern(absolute) : absolute);
	}
	return owned;
}

export class OwnershipGuard {
	private readonly owners = new Map<string, Array<string | RegExp>>();
	private readonly pending = new Map<string, Array<string | RegExp>>();
	private readonly running = new Set<string>();

	register(id: string, task: string, cwd: string): void {
		const paths = ownedPaths(task, cwd);
		if (paths) this.owners.set(id, paths);
	}

	registerPending(name: string, task: string, cwd: string): void {
		const paths = ownedPaths(task, cwd);
		if (paths) this.pending.set(name, paths);
	}

	private findPending(id: string): Array<string | RegExp> | undefined {
		// Try the exact name first, then names without the host's parent prefix.
		for (;;) {
			const paths = this.pending.get(id);
			if (paths) return paths;
			const dot = id.indexOf(".");
			if (dot === -1) return;
			id = id.slice(dot + 1);
		}
	}

	private pathsFor(id: string): Array<string | RegExp> | undefined {
		const paths = this.owners.get(id) ?? this.findPending(id);
		if (paths) return paths;
		const requested = id.replace(/-\d+$/, "");
		if (requested !== id) return this.findPending(requested);
	}

	markRunning(id: string): void {
		this.running.add(id);
	}

	release(id: string): void {
		this.running.delete(id);
	}

	clear(): void {
		this.owners.clear();
		this.pending.clear();
		this.running.clear();
	}

	conflict(callerId: string, paths: string[], cwd: string): { path: string; owner: string } | null {
		if (!this.running.size) return null;
		const callerPaths = this.pathsFor(callerId);
		for (const path of paths) {
			if (!path || path.includes("://")) continue;
			const target = resolveTarget(path, cwd);
			if (covers(callerPaths, target)) continue;
			for (const owner of this.running) {
				if (owner !== callerId && covers(this.pathsFor(owner), target)) return { path, owner };
			}
		}
		return null;
	}
}

const HASHLINE_HEADER = /^\[([^\r\n]+?)(?:#[0-9A-Fa-f]{4})?\]$/;

export function editTargets(toolName: unknown, input: unknown): string[] {
	if ((toolName !== "edit" && toolName !== "write") || typeof input !== "object" || input === null) return [];
	const paths: string[] = [];
	const add = (path: unknown) => {
		if (typeof path === "string" && path && !path.includes("://")) paths.push(path);
	};
	if ("path" in input) {
		const path = input.path;
		add(toolName === "write" && typeof path === "string" ? HASHLINE_HEADER.exec(path)?.[1] ?? path : path);
	}
	if (toolName === "edit") {
		if ("paths" in input && Array.isArray(input.paths)) for (const path of input.paths) add(path);
		if ("edits" in input && Array.isArray(input.edits)) {
			for (const edit of input.edits) {
				if (typeof edit === "object" && edit !== null && "rename" in edit) add(edit.rename);
			}
		}
		if ("input" in input && typeof input.input === "string") {
			const targets = /^[ \t]*(?:(\[[^\r\n]+\])|MV[ \t]+([^\r\n]+?)|\*\*\* (?:(?:Add|Update|Delete) File|Move to):[ \t]+([^\r\n]+?))[ \t]*\r?$/gm;
			for (const [, header, dest, patchPath] of input.input.matchAll(targets)) {
				if (header !== undefined) add(HASHLINE_HEADER.exec(header)?.[1]);
				else if (dest !== undefined) add(dest.replace(/^(["'])(.*)\1$/, "$2"));
				else add(patchPath);
			}
		}
	}
	return paths;
}
