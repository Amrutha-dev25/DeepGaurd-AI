import AlertMessage from '../../components/common/AlertMessage';

/** Shown disabled: the backend has no endpoint that accepts messages. */
export default function ContactForm() {
  return (
    <form onSubmit={(e) => e.preventDefault()}>
      <fieldset disabled className="space-y-4">
        <h4 className="text-xs font-bold text-gray-300 uppercase tracking-widest block mb-1 font-mono">
          Inquiry Dispatcher Form
        </h4>

        <AlertMessage message="Message submission is unavailable. This project has no service to receive messages, so nothing can be sent from this page." />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
          <div className="space-y-1.5">
            <label className="text-gray-400 font-semibold block">Operator Name</label>
            <input
              type="text"
              placeholder="e.g. Inspector Blake"
              className="w-full p-2.5 bg-gray-900 rounded-lg border border-gray-800 focus:border-cyan-500/50 text-white placeholder-gray-650 outline-none transition duration-200"
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-gray-400 font-semibold block">Routing Email</label>
            <input
              type="email"
              placeholder="operator@proton.me"
              className="w-full p-2.5 bg-gray-900 rounded-lg border border-gray-800 focus:border-cyan-500/50 text-white placeholder-gray-650 outline-none transition duration-200"
            />
          </div>
        </div>

        <div className="space-y-1.5 text-xs">
          <label className="text-gray-400 font-semibold block">Operational Category</label>
          <select
            className="w-full p-2.5 bg-gray-900 rounded-lg border border-gray-800 focus:border-cyan-500/50 text-white outline-none transition duration-200"
          >
            <option>Forensic Support</option>
            <option>Corporate License Integration</option>
            <option>Question About a Report</option>
          </select>
        </div>

        <div className="space-y-1.5 text-xs">
          <label className="text-gray-400 font-semibold block">Detailed Inquiry Message</label>
          <textarea
            rows={4}
            placeholder="Describe the anomalies or request technical support assistance details..."
            className="w-full p-2.5 bg-gray-900 rounded-lg border border-gray-800 focus:border-cyan-505/50 text-white placeholder-gray-650 outline-none resize-none transition duration-200"
          />
        </div>

        <button
          type="submit"
          className="w-full py-3 bg-gradient-to-r from-cyan-600 to-sky-700 text-white rounded-lg text-xs font-bold uppercase transition disabled:opacity-40"
        >
          Submission Unavailable
        </button>
      </fieldset>
    </form>
  );
}
