import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Loader2, Layers } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errMsg } from "@/lib/api";

// Starter flows shipped with the app (backend/templates.py). A template copies
// its steps into a new project, so the user points the demo at their product and
// records it instead of writing a script from an empty timeline.
export const TemplateGallery = ({ trigger }) => {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState(null);
  const [category, setCategory] = useState("all");
  const [picked, setPicked] = useState(null);
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || items) return;
    api.get("/templates")
      .then(({ data }) => setItems(Array.isArray(data?.templates) ? data.templates : []))
      .catch((e) => { toast.error(errMsg(e)); setItems([]); });
  }, [open, items]);

  const categories = useMemo(() => [...new Set((items || []).map((t) => t.category))], [items]);
  const shown = (items || []).filter((t) => category === "all" || t.category === category);

  const pick = (t) => {
    setPicked(t);
    setName(t.name);
    setUrl("");
  };

  const create = async (e) => {
    e.preventDefault();
    if (!picked) return;
    setBusy(true);
    try {
      const { data } = await api.post("/projects/from-template", {
        template_id: picked.id, target_url: url, name,
      });
      toast.success(`Started “${picked.name}” with ${data.steps?.length || picked.step_count} steps`);
      setOpen(false);
      navigate(`/projects/${data.id}`);
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) setPicked(null); }}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="sm:max-w-3xl border-slate-700/80 bg-slate-950/95 shadow-2xl max-h-[90vh] overflow-y-auto" data-testid="template-gallery">
        <DialogHeader>
          <DialogTitle className="font-display text-xl flex items-center gap-2"><Layers className="h-5 w-5 text-cyan-400" /> Start from a template</DialogTitle>
        </DialogHeader>
        <p className="text-sm text-slate-400 -mt-2">A template loads a written flow with captions and voiceover. Point it at your product, check the selectors, then record.</p>

        <div className="flex flex-wrap gap-2">
          {["all", ...categories].map((c) => (
            <button key={c} type="button" onClick={() => setCategory(c)}
              className={`h-8 px-3 rounded-full border text-xs capitalize ${category === c ? "border-cyan-500 text-cyan-200" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}
              data-testid={`template-category-${c}`}>{c}</button>
          ))}
        </div>

        {items === null ? (
          <div className="grid place-items-center py-10"><Loader2 className="h-5 w-5 animate-spin text-indigo-400" /></div>
        ) : (
          <div className="grid sm:grid-cols-2 gap-3" data-testid="template-list">
            {shown.map((t) => (
              <button key={t.id} type="button" onClick={() => pick(t)}
                className={`text-left rounded-xl border p-4 transition-colors ${picked?.id === t.id ? "border-cyan-500/60 bg-cyan-500/5" : "border-slate-800 bg-slate-900/60 hover:border-slate-600"}`}
                data-testid={`template-card-${t.id}`}>
                <div className="flex items-center justify-between gap-2">
                  <h3 className="font-semibold text-sm">{t.name}</h3>
                  <span className="font-mono text-[10px] uppercase text-slate-500">{t.step_count} steps</span>
                </div>
                <p className="text-xs text-slate-400 mt-1">{t.summary}</p>
                <div className="mt-3 flex flex-wrap gap-1">
                  <span className="rounded-full border border-slate-700 px-2 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">{t.category}</span>
                  {(t.tags || []).slice(0, 3).map((tag) => (
                    <span key={tag} className="rounded-full bg-slate-800/70 px-2 py-0.5 text-[10px] text-slate-400">{tag}</span>
                  ))}
                </div>
              </button>
            ))}
          </div>
        )}

        {picked && (
          <form onSubmit={create} className="rounded-xl border border-slate-700 bg-slate-900/60 p-4 space-y-3" data-testid="template-create-form">
            <div className="flex items-center gap-2 text-sm font-medium"><ArrowRight className="h-4 w-4 text-cyan-400" /> {picked.name}</div>
            <div className="grid sm:grid-cols-2 gap-3">
              <div className="space-y-1.5"><Label htmlFor="template-url">Your product URL</Label>
                <Input id="template-url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://app.yourproduct.com"
                  className="bg-slate-950" data-testid="template-url-input" /></div>
              <div className="space-y-1.5"><Label htmlFor="template-name">Project name</Label>
                <Input id="template-name" value={name} onChange={(e) => setName(e.target.value)} className="bg-slate-950" data-testid="template-name-input" /></div>
            </div>
            <div className="flex items-center justify-between gap-3">
              <p className="text-xs text-slate-500">The step labels are guesses. Open the studio, press Capture next, and fix any step that does not match.</p>
              <button type="submit" disabled={busy} className="h-10 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-500 font-medium flex items-center gap-2 disabled:opacity-60 shrink-0" data-testid="template-create-button">
                {busy && <Loader2 className="h-4 w-4 animate-spin" />} Create demo
              </button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
};
