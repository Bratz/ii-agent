// Temporary lint canary — verifies the two new no-restricted-syntax rules
// from Phase 12 fire on intentional violations. Delete before merging.
export const Canary = () => (
  <div className="bg-gradient-skyblue-lavender shadow-[0_4px_10px_rgba(0,0,0,0.2)]">
    test
  </div>
);
