/* The search in the app's own list of places. It runs in the browser and accepts spelling errors. */
window.BLR_PLACES = (() => {
  "use strict";

  // People leave these words out, or put in the wrong one.
  const FILLER = new Set(["a", "and", "at", "in", "of", "on", "the", "to"]);

  const SHORT_FORMS = { ave: "avenue", ft: "fort", mt: "mount" };
  const MINOR_COST = 0.15; // more than a few extra words cost, less than one typing error

  /** Make text comparable: no capitals, accents, or punctuation. */
  function fold(text) {
    return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
      .replace(/['’.]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
  }

  const toWords = (text) => fold(text).split(" ").filter(Boolean).map((word) => SHORT_FORMS[word] || word);

  /**
   * Make a search index.
   * places: objects with a label. "aliases" holds other names, if there are
   * some. "minor" is true for a place that few people travel to: it comes
   * after the others. Earlier places win when two match equally.
   */
  function index(places) {
    return places.map((place) => ({
      place,
      // A name with no Latin letters or digits has no words to match.
      names: [place.label, ...(place.aliases || [])].map(toWords).filter((words) => words.length),
    }));
  }

  /**
   * Count the typing errors that separate the typed word from the start of a
   * word. Two swapped letters are one error (optimal string alignment).
   */
  function errorsToPrefix(typed, word) {
    let before = null;
    let row = Array.from({ length: word.length + 1 }, (_, j) => j);
    for (let i = 1; i <= typed.length; i++) {
      const next = [i];
      for (let j = 1; j <= word.length; j++) {
        const same = typed[i - 1] === word[j - 1];
        next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (same ? 0 : 1));
        if (i > 1 && j > 1 && typed[i - 1] === word[j - 2] && typed[i - 2] === word[j - 1]) {
          next[j] = Math.min(next[j], before[j - 2] + 1);
        }
      }
      before = row;
      row = next;
    }
    return Math.min(...row);
  }

  /** 0 for the same word, 0.1 for its start, 1 or more for typing errors, Infinity for no match. */
  function wordCost(typed, word) {
    if (word === typed) return 0;
    if (word.startsWith(typed)) return 0.1;
    // An error in a short word or in a number makes a different word.
    if (typed.length < 3 || /\d/.test(typed)) return Infinity;
    const errors = errorsToPrefix(typed, word);
    return errors <= (typed.length < 8 ? 1 : 2) ? errors : Infinity;
  }

  /**
   * Find the places that match the text, best first. Return { places, exact }:
   * "exact" is false if the places match only with typing errors.
   * Each typed word, except a filler word, must match a word of the place, in any order. If a place
   * matches with no typing error, the result has no place that needs one.
   */
  function search(entries, text, limit) {
    const all = toWords(text);
    const main = all.filter((word) => !FILLER.has(word));
    const typed = main.length ? main : all;
    if (!typed.length) return { places: [], exact: false };
    const costs = typed.map(() => new Map());
    const found = [];
    entries.forEach((entry, order) => {
      let best = Infinity;
      for (const words of entry.names) {
        let total = 0.02 * Math.max(0, words.length - typed.length);
        // The filler words count here: "edge on" is the start of one name only.
        if (words.join(" ").startsWith(all.join(" "))) total -= 0.2;
        for (let t = 0; t < typed.length && total < best; t++) {
          let cheapest = Infinity;
          for (const word of words) {
            let cost = costs[t].get(word);
            if (cost === undefined) costs[t].set(word, cost = wordCost(typed[t], word));
            if (cost < cheapest) cheapest = cost;
          }
          total += cheapest;
          if (t === 0 && wordCost(typed[0], words[0]) !== cheapest) total += 0.2;
        }
        if (total < best) best = total;
      }
      if (best < Infinity) found.push({ place: entry.place, cost: best, sort: best + (entry.place.minor ? MINOR_COST : 0) + order * 1e-6 });
    });
    found.sort((a, b) => a.sort - b.sort);
    const exact = found.filter((f) => f.cost < 1);
    return {
      places: (exact.length ? exact : found).slice(0, limit).map((f) => f.place),
      exact: exact.length > 0,
    };
  }

  return { fold, index, search };
})();
