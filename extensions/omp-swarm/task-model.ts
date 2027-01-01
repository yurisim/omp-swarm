import { join } from "node:path";
import { parseObject } from "./state";

const SCRIPT = join(import.meta.dir, "../../skills/adversarial-review/pick_reviewer.py");

export interface TaskModel {
	model: string;
	/** Shown in the task UI as the reason for the choice. */
	note: string;
}

/** The slow role's model when it has more quota left than the task role; null keeps the task role. */
export async function pickTaskModel(cwd: string): Promise<TaskModel | null> {
	try {
		const proc = Bun.spawn(["python", SCRIPT, "--worker"], {
			cwd, stdin: "ignore", stdout: "pipe", stderr: "ignore", timeout: 10_000,
		});
		const output = await new Response(proc.stdout).text();
		if (await proc.exited !== 0) return null;
		const pick = parseObject(output);
		if (pick?.role !== "slow" || typeof pick.model !== "string" || typeof pick.note !== "string") return null;
		return { model: pick.model, note: pick.note };
	} catch {
		return null;
	}
}
