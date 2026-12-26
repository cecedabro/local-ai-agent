// What an empty chat says: a greeting that fits the time of day and three example prompts, other ones every time
// (chat/SPEC.md §9). ES module without DOM, for the tests. A click on an example sends it as it is, so each one has
// to work without anything added: when something is missing, the example itself asks for it.

/** "morning" 5–12, "afternoon" 12–18, "evening" 18–23, else "night", on the clock of the device. */
export function partOfDay(date) {
  const h = date.getHours();
  return h < 5 || h >= 23 ? "night" : h < 12 ? "morning" : h < 18 ? "afternoon" : "evening";
}

const HELLO = {
  any: ["Hi {name}, what's up?", "What's on your mind, {name}?", "Where shall we start, {name}?", "What are we working on, {name}?"],
  morning: ["Good morning, {name}", "Morning, {name}. Coffee first?", "A fresh start, {name}"],
  afternoon: ["Good afternoon, {name}", "How's the day going, {name}?", "What's next, {name}?"],
  evening: ["Good evening, {name}", "How was your day, {name}?", "Winding down, {name}?"],
  night: ["Still up, {name}?", "Hello, night owl", "Quiet hours, {name}"],
  monday: ["A new week, {name}"],
  friday: ["Almost weekend, {name}"],
  weekend: ["Happy weekend, {name}", "No rush today, {name}"],
};
const HELLO_UN = {
  any: ["Wake up, {name}…", "No filter, {name}", "Follow the white rabbit, {name}", "The line is open, {name}", "Red pill it is, {name}"],
  morning: ["You're up early, {name}…"],
  afternoon: ["Off the record, {name}"],
  evening: ["The night is coming, {name}…"],
  night: ["Can't sleep, {name}?", "Nobody else is awake, {name}…"],
};
const HELLO_EV = {
  any: ["Hi {name}, what do you want to look up?", "What does the evidence say, {name}?", "Which question today, {name}?"],
  morning: ["Good morning, {name}"], afternoon: ["Good afternoon, {name}"], evening: ["Good evening, {name}"], night: ["Still studying, {name}?"],
};

const ASK = {
  any: ["Help me write an email: ask me what it's about", "Explain something difficult in simple words: ask me what", "Quiz me on a topic I choose",
    "Help me make a decision: ask me questions first", "Teach me something I probably don't know", "Give me three ideas for a small side project",
    "Help me find a bug: ask me for the code", "Practise a job interview with me", "Explain how a language model works", "Suggest a book and tell me why"],
  morning: ["Plan my day with me: ask what I have to do", "Give me a 10-minute morning workout", "Suggest a quick breakfast"],
  afternoon: ["Help me get through my to-do list", "How do I beat the afternoon dip?", "Suggest something for dinner tonight"],
  evening: ["Help me look back on my day", "Suggest a film for tonight: ask what I like", "Something easy to cook in 20 minutes"],
  night: ["Help me clear my head before sleep", "Tell me a calm bedtime story", "Why do we dream?"],
  monday: ["Plan my week with me: ask what's coming up"],
  weekend: ["Give me ideas for the weekend", "Suggest a day trip in the Netherlands"],
};
const ASK_UN = {
  any: ["Write a dark short story", "Argue the unpopular side of a debate I pick", "Give me blunt feedback: ask me for my plan", "Write a villain's monologue",
    "Tell me what's wrong with my idea: ask me what it is", "Write a noir scene in the rain", "Roast my excuses: ask me for one", "Start a grim fairy tale, let me choose what happens"],
  evening: ["Write a horror story for tonight"],
  night: ["Write something unsettling, set at 3 a.m."],
};
const ASK_EV = {
  any: ["Helpt vitamine D tegen winterdepressie?", "Is ibuprofen veilig tijdens de zwangerschap?", "Wat zegt het RIVM over griepprik bij 60-plussers?",
    "Helpt magnesium tegen spierkrampen?", "Verlaagt minder zout eten de bloeddruk?", "Werkt melatonine bij inslaapproblemen?",
    "Hoe effectief is de HPV-vaccinatie?", "Helpt krachttraining bij artrose van de knie?", "Wat zegt het RIVM over kinkhoest bij baby's?",
    "Helpen probiotica bij diarree door antibiotica?"],
};

const SETS = { general: [HELLO, ASK], uncensored: [HELLO_UN, ASK_UN], evidence: [HELLO_EV, ASK_EV] };
const lists = (set, date) => {
  const day = date.getDay();
  return [set[partOfDay(date)], set[day === 1 ? "monday" : day === 5 ? "friday" : day === 0 || day === 6 ? "weekend" : ""]].flatMap((l) => l || []);
};

function draw(from, n, random) {
  const left = [...from], out = [];
  while (out.length < n && left.length) out.push(left.splice(Math.floor(random() * left.length), 1)[0]);
  return out;
}

let before = "";
/** The greeting for this moment, half of the time one about the time or the day. Never the same one twice in a row. */
export function greeting(profile, name, date = new Date(), random = Math.random) {
  const set = (SETS[profile] || SETS.general)[0], now = lists(set, date);
  const from = (now.length && random() < 0.5 ? now : set.any).filter((t) => t !== before);
  before = draw(from.length ? from : set.any, 1, random)[0];
  return before.replace("{name}", () => name);
}

let shown = [];
/** Three examples: one that fits the moment, if there is one, and others. None of the three from the last time. */
export function examples(profile, date = new Date(), random = Math.random) {
  const set = (SETS[profile] || SETS.general)[1], fresh = (l) => l.filter((t) => !shown.includes(t));
  const now = draw(fresh(lists(set, date)), 1, random);
  shown = [...now, ...draw(fresh(set.any), 3 - now.length, random)];
  return shown;
}
