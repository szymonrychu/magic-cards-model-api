/** Every setting on one page. */
import { useEffect } from "react";
import { STEPS } from "../board/phaseIcons";
import type { Controller } from "../game/controller";
import { canVibrate } from "./haptics";
import type { ServerPassing } from "./server";
import { StoredAnswers } from "./StoredAnswers";
import { PLAYMATS, type Motion, type Playmat, type Settings, type Side } from "./settings";
import { usePassing } from "./usePassing";

const withSide = (side: Side, which: "mine" | "theirs", on: boolean): Side => {
  const mine = which === "mine" ? on : side === "mine" || side === "both";
  const theirs = which === "theirs" ? on : side === "theirs" || side === "both";
  return mine && theirs ? "both" : mine ? "mine" : theirs ? "theirs" : "off";
};

function Switch({ name, testid, on, set }: { name: string; testid: string; on: boolean; set(on: boolean): void }) {
  return (
    <label>
      <input type="checkbox" data-testid={testid} checked={on} onChange={(e) => set(e.target.checked)} />
      {name}
    </label>
  );
}

function Stops({ passing }: { passing: ServerPassing }) {
  return (
    <table className="settings-stops">
      <thead>
        <tr>
          <th scope="col">Stop at</th>
          <th scope="col">My turn</th>
          <th scope="col">Their turn</th>
        </tr>
      </thead>
      <tbody>
        {STEPS.filter((s) => !s.noStop).map((step) => {
          const side = passing.side(step.id);
          return (
            <tr key={step.id}>
              <th scope="row">
                {step.name}
                {step.id === "combat_damage" && passing.firstStrikeOnly() && " (first strike only)"}
              </th>
              {(["mine", "theirs"] as const).map((which) => (
                <td key={which}>
                  <input
                    type="checkbox"
                    data-testid={`set-${step.id}-${which}`}
                    aria-label={`Stop at ${step.name}, ${which === "mine" ? "my" : "their"} turn`}
                    checked={side === which || side === "both"}
                    onChange={(e) => void passing.setSide(step.id, withSide(side, which, e.target.checked))}
                  />
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function SettingsPage({ controller, settings, close }: { controller: Controller; settings: Settings; close(): void }) {
  const passing = usePassing(controller, settings);
  const account = settings.account();
  const device = settings.device();
  useEffect(() => {
    const esc = (event: KeyboardEvent) => event.key === "Escape" && close();
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, [close]);
  const flag = (name: "onStack" | "askAttackers" | "keepPriorityByDefault") => (on: boolean) => controller.rules.setFlag(name, on);
  const now = passing?.settings();
  return (
    <div className="settings" role="dialog" aria-label="Settings" data-settings data-testid="settings">
      <header>
        <h2>Settings</h2>
        <button type="button" data-testid="settings-close" onClick={close}>
          Close
        </button>
      </header>
      {passing && now && (
        <section>
          <h3>Passing</h3>
          <Stops passing={passing} />
          <Switch name="Stop on anything on the stack" testid="set-on-stack" on={now.on_stack} set={flag("onStack")} />
          <Switch name="Stop at my own attack" testid="set-own-attack" on={now.at_own_attack} set={flag("askAttackers")} />
          <Switch name="Keep priority" testid="set-keep" on={now.keep_priority} set={flag("keepPriorityByDefault")} />
          <StoredAnswers passing={passing} />
        </section>
      )}
      <section>
        <h3>Look</h3>
        <label>
          Animation speed
          <select data-testid="set-animation" value={account.animation} onChange={(e) => settings.setAccount({ animation: e.target.value as Motion })}>
            <option value="normal">Normal</option>
            <option value="fast">Fast</option>
            <option value="off">Off</option>
          </select>
        </label>
        <label>
          Card face, on this device
          <select data-testid="set-face" value={device.face} onChange={(e) => settings.setDevice({ face: e.target.value as "auto" })}>
            <option value="auto">Tiles on phones, whole cards elsewhere</option>
            <option value="tile">Art tiles</option>
            <option value="whole">Whole cards</option>
          </select>
        </label>
        <label>
          Playmat
          <select data-testid="set-playmat" value={account.playmat} onChange={(e) => settings.setAccount({ playmat: e.target.value as Playmat })}>
            {PLAYMATS.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {canVibrate() && <Switch name="Vibration, on this device" testid="set-vibration" on={device.vibration} set={(vibration) => settings.setDevice({ vibration })} />}
        <Switch name="Mute buddy in this game" testid="set-mute" on={settings.muted()} set={settings.setMuted} />
      </section>
    </div>
  );
}
