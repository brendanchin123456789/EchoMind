export const panelSpring = {
  type: "spring",
  stiffness: 300,
  damping: 30,
  mass: 0.85,
};
export const tabSpring = {
  type: "spring",
  stiffness: 440,
  damping: 36,
  mass: 0.65,
};

// Absolute phase offsets coordinate elements across the existing grid and topbar.
export const entranceVariants = {
  hidden: ({ x = 0, y = 0 }) => ({ x, y, opacity: 0 }),
  visible: ({ delay = 0, instant = false }) => ({
    x: 0,
    y: 0,
    opacity: 1,
    transition: instant
      ? { duration: 0 }
      : {
          ...panelSpring,
          delay,
          opacity: { duration: 0.18, delay, ease: [0.22, 1, 0.36, 1] },
        },
  }),
};
