import { Mail, MapPin, Phone } from 'lucide-react';

export default function FacilityInfo() {
  return (
    <div className="md:col-span-5">
      <div className="bg-gray-950 border border-gray-900 p-6 rounded-2xl space-y-6 shadow-md flex flex-col justify-between h-full min-h-[360px]">
        <div>
          <h4 className="text-xs font-bold text-white font-mono uppercase tracking-wider mb-4 border-b border-gray-900 pb-2">Example Contact Details</h4>

          <div className="space-y-4 text-xs">
            <div className="flex items-start gap-3">
              <MapPin className="w-4.5 h-4.5 text-cyan-400 mt-0.5 flex-shrink-0" />
              <div>
                <strong className="text-gray-300 block font-semibold">Headquarters Location</strong>
                <span className="text-gray-450 mt-0.5 block leading-relaxed">
                  844 Security Circle, Cyber Heights<br />Suite 702, DC 20024
                </span>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <Mail className="w-4.5 h-4.5 text-cyan-400 mt-0.5 flex-shrink-0" />
              <div>
                <strong className="text-gray-300 block font-semibold">General Intake Mail</strong>
                <span className="text-gray-450 block mt-0.5 font-mono text-[11px]">
                  intake@forensicslab.sec
                </span>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <Phone className="w-4.5 h-4.5 text-cyan-400 mt-0.5 flex-shrink-0" />
              <div>
                <strong className="text-gray-300 block font-semibold">Hotline</strong>
                <span className="text-gray-450 mt-0.5 block font-mono text-[11px]">
                  +1 (415) 555-0192 (VoIP)
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className="border-t border-gray-900 pt-4 flex items-center justify-between">
          <span className="text-[9px] font-mono bg-cyan-950 text-cyan-400 px-2.5 py-1 rounded border border-cyan-900/50 uppercase tracking-widest font-extrabold">
            Placeholders, not real contacts
          </span>
        </div>
      </div>
    </div>
  );
}
