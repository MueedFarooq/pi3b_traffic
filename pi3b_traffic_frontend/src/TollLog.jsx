const CLASS_LABEL = { car: "Car", heavy_vehicle: "Heavy vehicle", motorbike: "Motorbike" };

function clock(ts) {
  return new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
}

const BELT = {
  NO_SEATBELT: ["warn-red", "VIOLATION: NO SEATBELT"],
  SEATBELT_ON: ["ok", "COMPLIANT: SEATBELT ON"],
};

function Card({ ev, fresh }) {
  const ok = ev.status === "TOLL LOGGED";
  const belt = BELT[ev.seatbelt_status];
  return (
    <li className={`toll-card ${fresh ? "fresh" : ""} ${ev.seatbelt_status === "NO_SEATBELT" ? "violation" : ""}`}>
      {ev.image ? <img className="toll-photo" src={ev.image} alt={`${ev.vehicle_class} #${ev.track_id}`} /> : null}
      <div className="toll-row">
        <span className={`badge ${ok ? "ok" : "warn"}`}>{ev.status}</span>
        <span className="toll-time">{clock(ev.timestamp)}</span>
      </div>
      {belt && (
        <div className="toll-row">
          <span className={`badge ${belt[0]}`}>{belt[1]}</span>
          <span className="toll-time">{Math.round((ev.seatbelt_conf ?? 0) * 100)}%</span>
        </div>
      )}
      <div className="toll-plate">
        {ev.plate_image && <img src={ev.plate_image} alt="plate" />}
        <b>{ev.plate_text ?? "—"}</b>
      </div>
      <div className="toll-meta">{CLASS_LABEL[ev.vehicle_class] ?? ev.vehicle_class} · track {ev.track_id}</div>
    </li>
  );
}

/** Sidebar of the most recent gate events. Newest card slides in at the top. */
export default function TollLog({ logs }) {
  if (logs.length === 0) return null;
  return (
    <aside className="toll">
      <h3>TOLL GATE LOG <span>{logs.length}</span></h3>
      <ul>
        {logs.map((ev, i) => <Card key={ev.id} ev={ev} fresh={i === 0} />)}
      </ul>
    </aside>
  );
}
