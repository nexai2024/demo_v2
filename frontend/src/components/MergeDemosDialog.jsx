import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { GitMerge, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { api, errMsg } from "@/lib/api";

export function MergeDemosDialog({ trigger }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [list, setList] = useState(null);
  const [picked, setPicked] = useState([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const onOpen = (next) => {
    setOpen(next);
    if (!next) return;
    setPicked([]);
    setName("");
    setList(null);
    api.get("/projects", { params: { view: "active" } })
      .then(({ data }) => setList((Array.isArray(data) ? data : []).filter((p) => (p.step_count || 0) > 0)))
      .catch((e) => { setList([]); toast.error(errMsg(e)); });
  };
  const toggle = (id) => setPicked((arr) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]));
  const submit = async () => {
    if (picked.length < 2) return toast.error("Pick at least two demos");
    setBusy(true);
    try {
      const { data } = await api.post("/projects/merge", { project_ids: picked, name: name.trim() });
      toast.success(data.run
        ? `Merged ${picked.length} demos. The MP4 is rendering in the new demo.`
        : `Merged ${picked.length} demos into one timeline.`);
      setOpen(false);
      navigate(`/projects/${data.project.id}`);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="bg-slate-950 border-slate-800 max-w-lg" data-testid="merge-demos-dialog">
        <DialogHeader>
          <DialogTitle>Merge demos into one video</DialogTitle>
          <DialogDescription>
            Pick demos in the order they should play, for example login, dashboard review, then account creation.
            Their steps are joined in one new demo, and an MP4 render starts. The original demos stay as they are.
          </DialogDescription>
        </DialogHeader>
        {list === null ? (
          <div className="py-6 grid place-items-center"><Loader2 className="h-5 w-5 animate-spin text-slate-500" /></div>
        ) : list.length < 2 ? (
          <p className="text-sm text-slate-400" data-testid="merge-demos-empty">You need at least two demos with steps to merge. Record your demos first.</p>
        ) : (
          <div className="space-y-3">
            <ul className="max-h-64 overflow-y-auto rounded-lg border border-slate-800 divide-y divide-slate-800" data-testid="merge-demos-list">
              {list.map((p) => {
                const order = picked.indexOf(p.id);
                return (
                  <li key={p.id}>
                    <label className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-slate-900">
                      <Checkbox checked={order >= 0} onCheckedChange={() => toggle(p.id)} data-testid={`merge-pick-${p.id}`} />
                      <span className="flex-1 truncate">{p.name}</span>
                      <span className="font-mono text-[10px] text-slate-500">{p.step_count} steps</span>
                      {order >= 0 && (
                        <span className="rounded-full border border-cyan-500/40 bg-cyan-500/10 px-1.5 font-mono text-[10px] text-cyan-200" data-testid={`merge-order-${p.id}`}>{order + 1}</span>
                      )}
                    </label>
                  </li>
                );
              })}
            </ul>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Merged demo name (optional)" className="bg-slate-950 h-9" data-testid="merge-name-input" />
            <p className="text-xs text-slate-500">The number shows play order. Uncheck and check a demo again to move it to the end.</p>
          </div>
        )}
        <DialogFooter>
          <button type="button" onClick={() => setOpen(false)} className="h-9 px-3 rounded-lg border border-slate-700 text-sm" data-testid="merge-cancel">Cancel</button>
          <button type="button" onClick={submit} disabled={busy || picked.length < 2} className="h-9 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-medium disabled:opacity-40 flex items-center gap-2" data-testid="merge-submit">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitMerge className="h-4 w-4" />} Merge {picked.length || ""} demos
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
