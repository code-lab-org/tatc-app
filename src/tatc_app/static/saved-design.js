// The saved design of the user's account that the current design is of, if any
// (see library.js).

const SAVED_DESIGN_KEY = "tatc-saved-design";

// the saved design ({id, name}) last opened or saved, which the current
// design updates (and runs save under); null for a design that is not saved
export let savedDesignRef = null;

// Called after it changes.
const savedDesignListeners = [];

export function onSavedDesignChange(listener) {
  savedDesignListeners.push(listener);
}

export function setSavedDesignRef(ref) {
  savedDesignRef = ref;
  try {
    if (ref) {
      window.localStorage.setItem(SAVED_DESIGN_KEY, JSON.stringify(ref));
    } else {
      window.localStorage.removeItem(SAVED_DESIGN_KEY);
    }
  } catch {
    // storage may be unavailable (for example, in a private window)
  }
  _.forEach(savedDesignListeners, function(listener) { listener(); });
}

// Loads the saved design of the design that the browser stores.
export function loadSavedDesignRef() {
  try {
    const ref = JSON.parse(window.localStorage.getItem(SAVED_DESIGN_KEY));
    savedDesignRef = ref && ref.id && ref.name ? ref : null;
  } catch {
    savedDesignRef = null;
  }
}
