// What each external service would receive, in the user's words. The names must match ExternalService
// and ORIGINS in backend/app/core/consent.py. tests/unit/externalServices.test.ts checks this.
// If a prompt in backend/app/investigator/prompts.py changes, check these texts.

export interface ExternalService {
  id: string;
  name: string;
  host: string;
  purpose: string;
  /** Data about the file itself. */
  sends: string;
  /** What other services said about the file, or "No." */
  fromOthers: string;
}

const ORIGINAL = 'The original picture file, including hidden data in it such as location (GPS), camera details, author and comments.';

export const EXTERNAL_SERVICES: ExternalService[] = [
  {
    id: 'sightengine',
    name: 'Sightengine',
    host: 'api.sightengine.com',
    purpose: 'Deepfake detector',
    sends: `${ORIGINAL} A picture over 2,048 pixels is normally sent as a smaller copy instead. For a video: up to 5 frames, `
      + 'not the video file.',
    fromOthers: 'No.',
  },
  {
    id: 'nvidia',
    name: 'NVIDIA',
    host: 'integrate.api.nvidia.com',
    purpose: 'Second opinion on the picture, and a stand-in for Groq. Gives an opinion only if Groq or Gemini is ticked too',
    sends: `${ORIGINAL} For a video: one frame, not the video file. Also: file type and size, number of faces, number of metadata `
      + 'entries, whether camera, software and date are recorded, and names of editing or AI software. If it writes the report: '
      + 'also file hashes and measurements.',
    fromOthers: 'Yes. The file summary written by Groq or Gemini and, if it writes the report, results and descriptions of '
      + 'the picture from Sightengine, Gemini and Tavily.',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    host: 'generativelanguage.googleapis.com',
    purpose: 'Chooses the next step, gives a second opinion, and is a stand-in for Groq',
    sends: `${ORIGINAL} For a video: one frame, not the video file. Also: file type and size, number of faces, number of metadata `
      + 'entries, whether camera, software and date are recorded, and names of editing or AI software. If it writes the report: '
      + 'also file hashes and measurements.',
    fromOthers: 'Yes. Results and descriptions of the picture from Sightengine and NVIDIA, the file summary written by Groq '
      + 'or NVIDIA and, if it writes the report, search results from Tavily.',
  },
  {
    id: 'groq',
    name: 'Groq',
    host: 'api.groq.com',
    purpose: 'Sorts the file and writes the report',
    sends: 'Not the picture. File type and size, number of faces, file hashes, measurements, number of metadata entries and '
      + 'names of editing or AI software.',
    fromOthers: 'Yes. Results and descriptions of the picture from Sightengine, NVIDIA and Gemini, and search results from Tavily.',
  },
  {
    id: 'tavily',
    name: 'Tavily',
    host: 'api.tavily.com',
    purpose: 'Web search for the report. Used only if Groq, NVIDIA or Gemini is ticked too',
    sends: 'Not the picture. Search words written by the report model. They can describe what the picture shows, and can include '
      + 'file hashes, measurements, names of editing or AI software and other technical details from the report.',
    fromOthers: 'Yes. Groq, NVIDIA or Gemini writes the search words, and can use what the other services said.',
  },
];
