import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';

const words = ['Voice', 'Notes', 'Focus', 'Audio', 'Clarity', 'Mind.'];
const lift = [0.22, 1, 0.36, 1];

export default function EchoMindLoader({ onReveal, onDone, ready = true }) {
  const reduced = useReducedMotion();
  const [visible, setVisible] = useState(true);
  const [elapsed, setElapsed] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => {
      setElapsed(true);
    }, reduced ? 0 : 2200);
    return () => clearTimeout(timer);
  }, [reduced]);
  useEffect(() => {
    if (elapsed && ready) { onReveal?.(); setVisible(false); }
  }, [elapsed, ready, onReveal]);

  function rise(i) {
    return {
      initial: { y: '110%' }, animate: { y: 0 },
      transition: { duration: 0.38, delay: i * 0.04, ease: lift },
    };
  }
  return <AnimatePresence onExitComplete={onDone}>
    {visible && <motion.div className="fixed inset-0 z-50 flex items-center justify-center overflow-hidden bg-black text-white"
      role="status" aria-label="Opening EchoMind" key="curtain" initial={false}
      exit={reduced ? { opacity: 0 } : { y: '-100%' }}
      transition={{ duration: reduced ? 0.3 : 0.55, ease: [0.76, 0, 0.24, 1] }}>
      <div aria-hidden="true" className="flex items-center text-4xl sm:text-5xl md:text-6xl font-bold tracking-tight">
        <span className="mr-3 flex items-center gap-1 overflow-hidden">
          {[0.28, 0.54, 0.76, 0.48, 0.24].map((height,i) =>
            <motion.i key={i} {...(reduced ? {} : rise(i))} className="block w-1 rounded-full bg-white" style={{ height: height+'em' }} />)}
        </span>
        {reduced ? 'EchoMind.' : <>
          <span className="flex overflow-hidden">{[...'Echo'].map((ch,i) =>
            <motion.span key={ch} {...rise(i)}>{ch}</motion.span>)}</span>
          <motion.span className="relative block overflow-hidden" style={{ height:'1.15em', lineHeight:1.15,
            maskImage:'linear-gradient(to bottom, transparent, black 18%, black 82%, transparent)' }}
            initial={{ width:0 }} animate={{ width:['0em','3.2em','2.65em'] }}
            transition={{ delay:0.6,duration:1.25,times:[0,0.32,1],ease:lift }}>
            <motion.span className="block" animate={{ y:'-5.75em' }}
              transition={{ delay:0.6,duration:1.25,ease:[0.45,0,0.16,1] }}>
              {words.map(word => <span key={word} className="block" style={{height:'1.15em'}}>{word}</span>)}
            </motion.span>
          </motion.span>
        </>}
      </div>
    </motion.div>}
  </AnimatePresence>;
}
