import { EXTERNAL_SERVICES } from './externalServices';

interface ExternalServicesConsentProps {
  chosen: readonly string[];
  onChange: (chosen: string[]) => void;
  disabled: boolean;
}

/** One box per service, none ticked at first. The choice counts for the next file only. */
export default function ExternalServicesConsent({ chosen, onChange, disabled }: ExternalServicesConsentProps) {
  return (
    <fieldset id="external-services" disabled={disabled} className="mb-5 rounded-xl border border-gray-800 p-4 disabled:opacity-50">
      <legend className="px-2 text-xs font-semibold text-gray-200">External services for the next file (optional)</legend>
      <p className="text-xs text-gray-400 leading-relaxed">
        Tick a service before you choose the file to allow data about it to be sent there. With nothing ticked, the file is
        measured by the DeepGuard backend only and the result is inconclusive. Each tick allows that one service, for one
        file. A service that is switched off or has no key in the backend is not used.
      </p>
      <ul className="mt-3 space-y-3">
        {EXTERNAL_SERVICES.map(({ id, name, host, purpose, sends, fromOthers }) => (
          <li key={id} className="flex items-start gap-3">
            <input
              type="checkbox"
              id={`allow-${id}`}
              aria-describedby={`allow-${id}-details`}
              checked={chosen.includes(id)}
              onChange={(e) => onChange(e.target.checked ? [...chosen, id] : chosen.filter((other) => other !== id))}
              className="mt-0.5 h-4 w-4 flex-shrink-0 accent-cyan-500"
            />
            <div className="text-xs leading-relaxed">
              <label htmlFor={`allow-${id}`} className="font-semibold text-gray-200 cursor-pointer">
                Send to {name} <span className="font-normal text-gray-400">({host})</span>
              </label>
              <div id={`allow-${id}-details`} className="text-gray-400">
                <p>{purpose}.</p>
                <p><span className="text-gray-300">Sent:</span> {sends}</p>
                <p><span className="text-gray-300">Output of other services also sent:</span> {fromOthers}</p>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}
