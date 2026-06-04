import { useEffect, useState } from "react";

export const THINKING_WORDS = [
  "Accomplishing", "Actioning", "Actualizing", "Architecting", "Baking",
  "Beaming", "Beboppin'", "Befuddling", "Billowing", "Blanching",
  "Bloviating", "Boogieing", "Boondoggling", "Booping", "Bootstrapping",
  "Brewing", "Burrowing", "Calculating", "Canoodling", "Caramelizing",
  "Cascading", "Catapulting", "Cerebrating", "Channelling", "Choreographing",
  "Churning", "Clauding", "Coalescing", "Cogitating", "Combobulating",
  "Composing", "Computing", "Concocting", "Considering", "Contemplating",
  "Cooking", "Crafting", "Creating", "Crystallizing", "Cultivating",
  "Crunching", "Deciphering", "Deliberating", "Determining", "Dilly-dallying",
  "Discombobulating", "Doing", "Doodling", "Drizzling", "Ebbing",
  "Effecting", "Elucidating", "Embellishing", "Enchanting", "Envisioning",
  "Evaporating", "Fermenting", "Fiddle-faddling", "Finagling", "Flambéing",
  "Flibbertigibbeting", "Flowing", "Flummoxing", "Fluttering", "Forging",
  "Forming", "Frosting", "Frolicking", "Gallivanting", "Galloping",
  "Garnishing", "Generating", "Germinating", "Gitifying", "Grooving",
  "Gusting", "Harmonizing", "Hashing", "Hatching", "Herding",
  "Hibernating", "Honking", "Hullaballooing", "Hyperspacing", "Ideating",
  "Imagining", "Improvising", "Incubating", "Inferring", "Infusing",
  "Ionizing", "Jitterbugging", "Julienning", "Kneading", "Leavening",
  "Levitating", "Lollygagging", "Manifesting", "Marinating", "Meandering",
  "Metamorphosing", "Misting", "Moonwalking", "Moseying", "Mulling",
  "Mustering", "Musing", "Nebulizing", "Nesting", "Noodling",
  "Nucleating", "Orbiting", "Orchestrating", "Osmosing", "Perambulating",
  "Percolating", "Perusing", "Philosophising", "Photosynthesizing", "Pollinating",
  "Pontificating", "Pondering", "Pouncing", "Precipitating", "Prestidigitating",
  "Processing", "Proofing", "Propagating", "Puttering", "Puzzling",
  "Quantumizing", "Razzle-dazzling", "Razzmatazzing", "Recombobulating", "Reticulating",
  "Roosting", "Ruminating", "Sautéing", "Scampering", "Scheming",
  "Schlepping", "Scurrying", "Seasoning", "Shenaniganing", "Shimmying",
  "Simmering", "Skedaddling", "Sketching", "Slithering", "Smooshing",
  "Sock-hopping", "Spelunking", "Spinning", "Sprouting", "Stewing",
  "Sublimating", "Sussing", "Swirling", "Swooping", "Symbioting",
  "Synthesizing", "Tempering", "Thinking", "Thundering", "Tinkering",
  "Tomfoolering", "Topsy-turvying", "Transfiguring", "Transmuting", "Twisting",
  "Undulating", "Unfurling", "Unravelling", "Vibing", "Waddling",
  "Wandering", "Warping", "Whatchamacalliting", "Whirlpooling", "Whirring",
  "Whisking", "Wibbling", "Working", "Wrangling", "Zesting", "Zigzagging",
];

function randomThinkingWord(previous?: string): string {
  if (THINKING_WORDS.length <= 1) {
    return THINKING_WORDS[0] ?? "Thinking";
  }

  let next = previous;
  while (next === previous) {
    next = THINKING_WORDS[Math.floor(Math.random() * THINKING_WORDS.length)];
  }
  return next ?? "Thinking";
}

export function ThinkingIndicator() {
  const [word, setWord] = useState(() => randomThinkingWord());
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  useEffect(() => {
    const wordTimer = window.setInterval(() => {
      setWord((current) => randomThinkingWord(current));
    }, 2200);
    const elapsedTimer = window.setInterval(() => {
      setElapsedSeconds((current) => current + 1);
    }, 1000);

    return () => {
      window.clearInterval(wordTimer);
      window.clearInterval(elapsedTimer);
    };
  }, []);

  return (
    <div className="thinking-indicator" role="status">
      <span className="visually-hidden">Assistant is working</span>
      <span className="thinking-indicator-glyph" aria-hidden="true">*</span>
      <span className="thinking-indicator-word" aria-hidden="true">{word}...</span>
      <span className="thinking-indicator-time" aria-hidden="true">({elapsedSeconds}s)</span>
    </div>
  );
}
