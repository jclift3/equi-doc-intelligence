import { useState } from "react";
import { cls, post, useApi } from "../lib";
import { Badge, Button, Card, Empty, Loading, Page, Stat, Table } from "../ui";

type Ref = { type: string; id: number; title: string };

const show = (v: any) => (v == null || v === "" ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));

function ObjectView({ at, go }: { at: Ref; go: (r: Ref) => void }) {
  const { data: o, reload } = useApi<any>(`/objects/${at.type}/${at.id}`) as any;
  if (!o) return <Loading />;
  const act = async (name: string) => { await post(`/objects/${at.type}/${at.id}/actions/${name}`, {}); reload?.(); };
  return (
    <Card title={<span><span className="text-muted">{o.type}</span> · {o.title}</span>}
      right={o.interfaces.map((i: string) => <Badge key={i} tone="info">{i}</Badge>)}>
      <div className="grid grid-cols-2 gap-x-8 gap-y-1.5 text-[13px]">
        {Object.entries(o.properties).filter(([, v]) => v != null && v !== "").map(([k, v]) => (
          <div key={k} className="flex gap-3 border-b border-line/60 py-1">
            <span className="w-32 shrink-0 text-muted">{k.replace(/_/g, " ")}</span>
            <span className={cls("min-w-0 break-words", k.includes("quote") && "italic")}>{show(v).slice(0, 400)}</span>
          </div>
        ))}
      </div>
      {Object.entries(o.links as Record<string, Ref[]>).filter(([, v]) => v.length).map(([name, refs]) => (
        <div key={name} className="mt-4">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{name} · {refs.length}</div>
          <div className="flex flex-wrap gap-1.5">
            {refs.slice(0, 40).map((r) => (
              <button key={r.type + r.id} onClick={() => go(r)}
                className="rounded-md border border-line bg-white px-2 py-1 text-left text-[12.5px] hover:border-forest">{r.title}</button>
            ))}
            {refs.length > 40 && <span className="px-2 py-1 text-[12.5px] text-muted">and {refs.length - 40} more</span>}
          </div>
        </div>
      ))}
      {o.actions.length > 0 && (
        <div className="mt-4 flex items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Actions</span>
          {o.actions.map((a: string) => <Button key={a} small kind={a.startsWith("reject") ? "ghost" : "primary"} onClick={() => act(a)}>{a.replace(/_/g, " ")}</Button>)}
        </div>
      )}
      {o.history.length > 0 && (
        <div className="mt-4 text-[12.5px] text-muted">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-[0.08em]">Action log</div>
          {o.history.map((h: any, i: number) => (
            <div key={i}>{h.at?.slice(0, 16).replace("T", " ")} · {h.actor} · <b className="text-ink">{h.action.replace(/_/g, " ")}</b> · {show(h.before)} → {show(h.after)}</div>
          ))}
        </div>
      )}
    </Card>
  );
}

export default function Ontology() {
  const { data: sch, error } = useApi<any>("/ontology");
  const { data: people } = useApi<any[]>("/ontology/key-people");
  const [type, setType] = useState("Fund");
  const { data: list } = useApi<Ref[]>(`/objects/${type}`);
  const [at, setAt] = useState<Ref | null>(null);
  if (!sch) return <Loading error={error} />;
  const obj = sch.objects.find((o: any) => o.name === type);
  return (
    <Page kicker="Portfolio" title="Ontology"
      sub="What exists, how it links, and what a person may do to it. Every value, statement and mention of a person carries the line it rests on, and every action is logged with who, when, before and after.">
      <div className="grid grid-cols-5 gap-3">
        <Stat label="Object types" value={sch.objects.length} />
        <Stat label="Link types" value={sch.links.length} />
        <Stat label="Traits" value={sch.traits.length} note="The questions a statement answers" />
        <Stat label="Actions" value={sch.actions.length} note="The only way a person changes an object" />
        <Stat label="Functions" value={sch.functions.length} note="Computed in code" />
      </div>

      <Card title="Which funds depend on a named person, and has anything happened to them?" className="mt-5" pad={false}>
        {!people?.length ? <div className="p-5"><Empty>No named people read yet. Load the demo letters, or reprocess a letter, to fill this.</Empty></div> : (
          <Table head={["Person", "Fund", "Relation", "Event", "Period", "The line"]} dense>
            {people.map((p, i) => (
              <tr key={i}>
                <td className="font-medium">{p.person}<div className="text-[12px] font-normal text-muted">{p.role}</div></td>
                <td>{p.fund}</td><td>{p.relation.replace(/_/g, " ")}</td>
                <td>{p.event !== "none" && <Badge tone={p.event === "departed" ? "error" : "info"}>{p.event}</Badge>}</td>
                <td className="num">{p.period?.slice(0, 7)}</td>
                <td className="max-w-[420px] text-[12.5px] italic text-muted">“{p.quote}” <span className="not-italic">· {p.document}{p.page ? `, p. ${p.page}` : ""}</span></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <div className="mt-5 grid grid-cols-[300px_1fr] gap-5">
        <Card title="Objects" pad={false}>
          <div className="flex flex-wrap gap-1.5 border-b border-line p-3">
            {sch.objects.map((o: any) => (
              <button key={o.name} onClick={() => { setType(o.name); setAt(null); }}
                className={cls("rounded-full px-2.5 py-1 text-[12px]", type === o.name ? "bg-forest text-white" : "bg-paper text-muted hover:text-ink")}>{o.plural}</button>
            ))}
          </div>
          <div className="px-4 py-3 text-[12.5px] text-muted">{obj.about}</div>
          <div className="max-h-[420px] overflow-y-auto">
            {(list ?? []).map((r) => (
              <button key={r.id} onClick={() => setAt(r)}
                className={cls("block w-full truncate border-t border-line/60 px-4 py-2 text-left text-[13px] hover:bg-paper", at?.id === r.id && at?.type === r.type && "bg-paper font-medium")}>{r.title}</button>
            ))}
            {list && list.length === 0 && <div className="px-4 pb-4 text-[12.5px] text-muted">None yet.</div>}
          </div>
        </Card>
        <div className="space-y-5">
          {at ? <ObjectView key={at.type + at.id} at={at} go={setAt} /> : <Card><Empty>Pick an object to see its properties, its links, the actions available on it and its action log.</Empty></Card>}
          <Card title="Links and actions in the model" pad={false}>
            <Table head={["From", "Link", "To", "Meaning"]} dense>
              {sch.links.map((l: any, i: number) => <tr key={i}><td>{l.from}</td><td className="font-medium">{l.name}</td><td>{l.to}{l.many ? " (many)" : ""}</td><td className="text-muted">{l.about}</td></tr>)}
              {sch.actions.map((a: any) => <tr key={a.name}><td>{a.on}</td><td className="font-medium text-warn">{a.name.replace(/_/g, " ")}</td><td>action</td><td className="text-muted">{a.about}</td></tr>)}
            </Table>
          </Card>
        </div>
      </div>
    </Page>
  );
}
