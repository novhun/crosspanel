type LoadingSnapshot = {
  activeRequests: number;
  navigating: boolean;
  pulseCount: number;
};

type Listener = () => void;

let state: LoadingSnapshot = {
  activeRequests: 0,
  navigating: false,
  pulseCount: 0,
};

const listeners = new Set<Listener>();

function emit() {
  for (const listener of listeners) {
    listener();
  }
}

export const loadingBar = {
  requestStart() {
    state = { ...state, activeRequests: state.activeRequests + 1 };
    emit();
  },

  requestEnd() {
    const next = Math.max(0, state.activeRequests - 1);
    if (next !== state.activeRequests) {
      state = { ...state, activeRequests: next };
      emit();
    }
  },

  navigationStart() {
    state = { ...state, navigating: true, pulseCount: state.pulseCount + 1 };
    emit();
  },

  navigationEnd() {
    if (state.navigating) {
      state = { ...state, navigating: false };
      emit();
    }
  },

  pulse() {
    state = { ...state, pulseCount: state.pulseCount + 1 };
    emit();
  },

  getSnapshot(): LoadingSnapshot {
    return state;
  },

  subscribe(listener: Listener): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};
