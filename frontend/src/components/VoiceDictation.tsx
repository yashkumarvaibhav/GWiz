import { useEffect, useRef, useState } from "react";
import { Mic, Square } from "lucide-react";

/**
 * Browser-native voice dictation via the Web Speech API.
 *
 * No backend dependency, no OpenAI key, no audio upload — Chrome/Edge/Safari
 * stream microphone audio to the browser's built-in speech recognizer and we
 * just forward the interim and final transcripts to the parent.
 *
 * Firefox doesn't ship SpeechRecognition; the component detects that and
 * renders a disabled button with an explanation tooltip.
 */

type VoiceDictationProps = {
  className?: string;
  disabled?: boolean;
  onTranscript: (text: string, isFinal: boolean) => void;
  onError?: (message: string) => void;
};

type Status = "unsupported" | "idle" | "listening";

type SpeechRecognitionEventLike = {
  results: ArrayLike<{
    isFinal: boolean;
    0: { transcript: string };
  }>;
  resultIndex: number;
};

type SpeechRecognitionErrorLike = { error: string };

type SpeechRecognitionLike = {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
};

function getRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function VoiceDictation({ className = "", disabled, onTranscript, onError }: VoiceDictationProps) {
  const [status, setStatus] = useState<Status>(() =>
    getRecognitionCtor() ? "idle" : "unsupported",
  );
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const finalTextRef = useRef<string>("");

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore — already stopped
      }
    };
  }, []);

  function startListening() {
    const Ctor = getRecognitionCtor();
    if (!Ctor) {
      onError?.("This browser does not support speech recognition. Try Chrome, Edge, or Safari.");
      return;
    }
    const recognition = new Ctor();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = navigator.language || "en-US";

    finalTextRef.current = "";

    recognition.onresult = (event) => {
      let interim = "";
      let finalAdditions = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const transcript = result[0].transcript;
        if (result.isFinal) {
          finalAdditions += transcript;
        } else {
          interim += transcript;
        }
      }
      if (finalAdditions) {
        finalTextRef.current = (finalTextRef.current + " " + finalAdditions).trim();
        onTranscript(finalTextRef.current, true);
      } else if (interim) {
        onTranscript((finalTextRef.current + " " + interim).trim(), false);
      }
    };

    recognition.onerror = (event) => {
      if (event.error === "no-speech" || event.error === "aborted") return;
      onError?.(`Voice input error: ${event.error}`);
    };

    recognition.onend = () => {
      setStatus("idle");
      recognitionRef.current = null;
    };

    try {
      recognition.start();
      recognitionRef.current = recognition;
      setStatus("listening");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start the microphone.";
      onError?.(message);
    }
  }

  function stopListening() {
    try {
      recognitionRef.current?.stop();
    } catch {
      // ignore
    }
    setStatus("idle");
  }

  if (status === "unsupported") {
    return (
      <button
        aria-label="Voice input is not supported in this browser"
        className={`mic-button disabled ${className}`.trim()}
        disabled
        title="Voice input requires Chrome, Edge, or Safari (Firefox does not ship the Web Speech API)."
        type="button"
      >
        <Mic size={18} aria-hidden="true" strokeWidth={1.8} />
      </button>
    );
  }

  const isListening = status === "listening";
  return (
    <button
      aria-label={isListening ? "Stop dictation" : "Start dictation"}
      className={`mic-button ${isListening ? "recording" : ""} ${className}`.trim()}
      disabled={disabled}
      onClick={isListening ? stopListening : startListening}
      title={isListening ? "Stop dictation" : "Dictate your message"}
      type="button"
    >
      {isListening ? (
        <Square size={16} aria-hidden="true" strokeWidth={1.8} />
      ) : (
        <Mic size={18} aria-hidden="true" strokeWidth={1.8} />
      )}
    </button>
  );
}
