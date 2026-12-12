import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";

// Public try-it link. /demo opens the sample tour written by
// scripts/seed_demo.py, so a visitor can watch a finished showcase with no
// account. GET /api/demo answers {available: false} when nothing is seeded.
export default function DemoRedirect() {
  const navigate = useNavigate();
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    api.get("/demo")
      .then(({ data }) => {
        if (data?.available && data.share_id) navigate(`/share/${data.share_id}`, { replace: true });
        else setMissing(true);
      })
      .catch(() => setMissing(true));
  }, [navigate]);

  if (missing) {
    return (
      <div className="min-h-screen grid place-items-center px-6 text-center" data-testid="demo-missing">
        <div className="surface max-w-md p-6 space-y-3">
          <h1 className="text-xl font-bold">No sample tour on this server yet</h1>
          <p className="text-sm text-slate-400">
            Run <code className="text-slate-200">scripts/demo.sh</code> to seed one, then open this link again.
          </p>
          <Link to="/" className="text-cyan-400 text-sm">Back to home</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="min-h-screen grid place-items-center" data-testid="demo-loading">
      <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
    </div>
  );
}
