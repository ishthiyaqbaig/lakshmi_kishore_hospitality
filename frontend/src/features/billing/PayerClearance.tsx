import { useState } from "react";
import { apiRequest } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { extractApiErrorMessage } from "@/features/administration/api";

export function PayerClearance({module}: {module:"insurance"|"government-schemes"}) {
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  return <details className="rounded border p-3 text-sm">
    <summary>Settlement reversal clearance</summary>
    <p>Requires independent payer approval and matching hospital release evidence. The credit remains until Finance posts the reversal.</p>
    <form className="grid gap-2" onSubmit={async e => {
      e.preventDefault();
      const form = new FormData(e.currentTarget);
      setBusy(true);
      setMessage("");
      try {
        const {data} = await apiRequest<{journal:string;state:string}>("/"+module+"/settlements/"+encodeURIComponent(String(form.get("settlement")))+"/clearance/",{
          method:"POST",body:JSON.stringify({reason:form.get("reason")}),
        });
        setMessage("Clearance " + data.state + " / Finance journal " + data.journal);
      } catch(err) {setMessage(extractApiErrorMessage(err));}
      finally {setBusy(false);}
    }}>
      <label>Settlement UUID <input required name="settlement" className="rounded border p-2"/></label>
      <label>Reversal reason <input required name="reason" maxLength={300} className="rounded border p-2"/></label>
      <Button disabled={busy} type="submit">Record clearance</Button>
    </form>
    <p role="status">{message}</p>
  </details>;
}
