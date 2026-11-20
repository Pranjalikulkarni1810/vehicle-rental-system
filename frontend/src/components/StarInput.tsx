// 1-5 star input built from radio buttons, so it works with the keyboard and screen readers.
export function StarInput({ label, value, onChange, name }: {
  label: string; value: number; onChange: (v: number) => void; name: string;
}) {
  return (
    <fieldset>
      <legend className="label">{label}</legend>
      <div className="flex items-center gap-1">
        {[1, 2, 3, 4, 5].map((n) => (
          <label key={n} className="cursor-pointer">
            <input type="radio" name={name} value={n} checked={value === n} onChange={() => onChange(n)}
              className="peer sr-only" aria-label={`${n} star${n > 1 ? "s" : ""}`} />
            <span className={`text-3xl peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-indigo-600 ${n <= value ? "text-amber-400" : "text-slate-300"}`}
              aria-hidden>★</span>
          </label>
        ))}
        <span className="ml-2 text-sm text-slate-600">{value ? `${value} / 5` : "not rated"}</span>
      </div>
    </fieldset>
  );
}
