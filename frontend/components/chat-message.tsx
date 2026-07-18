"use client";

import { motion, AnimatePresence } from "framer-motion";
import { Check, CircleStop, Pencil, Folder, Zap, Brain, ChevronRight } from "lucide-react";
import { useState, useMemo } from "react";

import Action from "@/components/action";

import QuestionInput from "@/components/question-input";
import { ActionStep, Message } from "@/typings/agent";
import { getFileIconAndColor } from "@/utils/file-utils";
import { Button } from "./ui/button";
import EditQuestion from "./edit-question";
import { useAppContext } from "@/context/app-context";
import { PlanDisplay } from "./plan-display";
import { brandingConfig } from "@/config/branding";
import { MessageContent } from "@/components/message-content";
import { cleanContent } from '@/utils/content-cleaner';
import ResponseHeader, { copyAsMarkdown, formatModelName } from "@/components/response-header";
import { InterAgentThread, getThreadLength } from "@/components/inter-agent-thread";
import { AgentActivityBar } from "@/components/agent-activity-bar";
import { MessageFileAttachments } from "@/components/message-file-attachments";
import { useDeviceId } from "@/hooks/use-device-id";
// import { getCurrentUIMode } from '@/utils/ui-mode';

// Add this function before the ChatMessage component
// const cleanMessageContent = (content: string): string => {
//   // Remove <think> tags and their content
//   return content.replace(/<think>[\s\S]*?<\/think>/g, '').trim();
// };



interface ChatMessageProps {
  isReplayMode: boolean;
  messagesEndRef: React.RefObject<HTMLDivElement | null>;
  handleClickAction: (
    data: ActionStep | undefined,
    showTabOnly?: boolean
  ) => void;
  setCurrentQuestion: (value: string) => void;
  handleKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void;
  handleQuestionSubmit: (question: string) => void;
  handleEnhancePrompt: () => void;
  handleCancel: () => void;
  handleEditMessage: (newQuestion: string) => void;
  /** WebSocket instance for @mention autocomplete */
  socket?: WebSocket | null;
}

// ── Inline Thinking Block (collapsible, shown before assistant messages) ──
function InlineThinkingBlock({ messages }: { messages: { id: string; content?: string; timestamp: number }[] }) {
  const [expanded, setExpanded] = useState(false);

  if (!messages || messages.length === 0) return null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="mb-2 ml-1"
    >
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-secondary border border-border hover:bg-muted/50 transition-colors group"
        aria-label={expanded ? "Hide thinking steps" : "Show thinking steps"}
        aria-expanded={expanded}
      >
        <motion.div
          animate={{ rotate: expanded ? 90 : 0 }}
          transition={{ duration: 0.15 }}
        >
          <ChevronRight className="size-3.5 text-muted-foreground/60" />
        </motion.div>
        <Brain className="size-3.5 text-muted-foreground/60" />
        <span className="text-xs font-medium text-muted-foreground/60 group-hover:text-muted-foreground/80">
          Thinking
        </span>
        <span className="text-xs text-muted-foreground/40">
          {messages.length} {messages.length === 1 ? "step" : "steps"}
        </span>
        {!expanded && (
          <motion.div
            className="w-1.5 h-1.5 bg-muted-foreground/40 rounded-full"
            animate={{ scale: [1, 1.3, 1], opacity: [0.4, 0.8, 0.4] }}
            transition={{ duration: 2, repeat: Infinity }}
          />
        )}
      </button>
      <AnimatePresence>
        {expanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="overflow-hidden"
          >
            <div className="ml-2 mt-1 pl-3 border-l-2 border-border space-y-1 max-h-[300px] overflow-y-auto scrollbar-thin">
              {messages
                .sort((a, b) => a.timestamp - b.timestamp)
                .map((msg) => (
                  <div
                    key={msg.id}
                    className="text-xs text-muted-foreground/60 leading-relaxed py-0.5"
                  >
                    {msg.content}
                  </div>
                ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

const ChatMessage = ({
  messagesEndRef,
  isReplayMode,
  handleClickAction,
  setCurrentQuestion,
  handleKeyDown,
  handleQuestionSubmit,
  handleEnhancePrompt,
  handleCancel,
  handleEditMessage,
  socket,
}: ChatMessageProps) => {
  const { state, dispatch } = useAppContext();
  const { deviceId } = useDeviceId();
  const [collapsedPlans, setCollapsedPlans] = useState<Set<string>>(new Set());

  // Derive sessionId from workspaceInfo. Path-separator-agnostic so it works
  // for both Unix (workspace/<uuid>) and Windows (C:\...\workspace\<uuid>) —
  // the .split("/") pattern elsewhere in the codebase silently fails on Windows.
  const currentSessionId = useMemo(
    () => (state.workspaceInfo ? state.workspaceInfo.split(/[\\/]/).pop() || "" : ""),
    [state.workspaceInfo]
  );

  // Derive thinking level label from thinking_tokens setting
  const thinkingLevel = useMemo(() => {
    const tokens = state.toolSettings.thinking_tokens;
    if (!tokens || tokens <= 0) return undefined;
    if (tokens <= 5000) return "low";
    if (tokens <= 16000) return "medium";
    return "high";
  }, [state.toolSettings.thinking_tokens]);
  // const isCopilot = window.location.pathname.includes('copilot');
  const isCopilot = typeof window !== 'undefined' && window.location.pathname.includes('copilot');
  // Helper function to check if a message is the latest user message
  const isLatestUserMessage = (
    message: Message,
    allMessages: Message[]
  ): boolean => {
    const userMessages = allMessages.filter((msg) => msg.role === "user");
    return (
      userMessages.length > 0 &&
      userMessages[userMessages.length - 1].id === message.id
    );
  };

  const handleSetEditingMessage = (message?: Message) => {
    dispatch({ type: "SET_EDITING_MESSAGE", payload: message });
  };

  
  const togglePlanCollapse = (messageId: string) => {
    setCollapsedPlans(prev => {
      const next = new Set(prev);
      if (next.has(messageId)) {
        next.delete(messageId);
      } else {
        next.add(messageId);
      }
      return next;
    });
  };

  // ── Thread grouping: group consecutive inter-agent/system_notification messages ──
  // Each entry is either { type: "thread", messages, startIndex } or { type: "message", message, index }
  type MessageGroup =
    | { type: "thread"; messages: Message[]; startIndex: number }
    | { type: "message"; message: Message; index: number };

  const messageGroups = useMemo((): MessageGroup[] => {
    const groups: MessageGroup[] = [];
    const interAgentMsgs = state.messages.filter(m => m.role === "inter_agent" || m.role === "system_notification");
    // Debug logging suppressed — uncomment to debug inter-agent threading:
    // if (interAgentMsgs.length > 0) console.log("[chat-message] Found inter-agent messages:", interAgentMsgs.length);
    let i = 0;
    while (i < state.messages.length) {
      const msg = state.messages[i];
      if (msg.role === "inter_agent" || msg.role === "system_notification") {
        const threadLen = getThreadLength(state.messages, i);
        if (threadLen > 0) {
          // Debug: console.log("[chat-message] Grouping thread at index", i, "length", threadLen);
          groups.push({
            type: "thread",
            messages: state.messages.slice(i, i + threadLen),
            startIndex: i,
          });
          i += threadLen;
          continue;
        }
      }
      groups.push({ type: "message", message: msg, index: i });
      i++;
    }
    return groups;
  }, [state.messages]);

  // Check if there are any inter-agent messages for the activity bar
  const hasInterAgentMessages = useMemo(
    () => state.messages.some((m) => m.role === "inter_agent" || m.role === "system_notification"),
    [state.messages]
  );

  // ── Render ──────────────────────────────────────────────────────────────────
  let threadCounter = 0;

  return (
    <div className="col-span-4">
      <motion.div
        className="p-4 pt-0 w-full h-full max-h-[calc(100vh-230px)] overflow-y-auto relative"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.2, duration: 0.3 }}
      >
        {/* Agent Activity Bar — always visible, shows active agents at top */}
        <AgentActivityBar messages={state.messages} />

        {messageGroups.map((group) => {
          // ── Inter-agent thread group ──
          if (group.type === "thread") {
            threadCounter++;
            return (
              <div key={`thread-${group.startIndex}`} className="my-3">
                <InterAgentThread messages={group.messages} />
              </div>
            );
          }

          // ── Regular message ──
          const message = group.message;
          const index = group.index;

          // Show thinking block before the LAST assistant message when thinking exists
          const isLastAssistantMessage =
            message.role === "assistant" &&
            state.messages.slice(index + 1).every((m) => m.role !== "assistant");
          const showThinkingBefore =
            isLastAssistantMessage &&
            state.thinkingMessages.length > 0;

          return (
          <div key={`msg-wrapper-${index}-${message.id}`}>
          {showThinkingBefore && (
            <InlineThinkingBlock messages={state.thinkingMessages} />
          )}
          <motion.div
            key={`msg-${index}-${message.id}`}
            className={`mb-4 ${
              message.role === "user" ? "text-right" : "text-left"
            } ${message.role === "user" && !message.files && "mb-8"}`}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.1 * Math.min(index, 5), duration: 0.3 }}
          >
            {message.files && message.files.length > 0 && (
              <div className="flex flex-col gap-2 mb-2">
                {(() => {
                  // First, identify any folders in the files array
                  const folderFiles = message.files.filter((fileName) =>
                    fileName.match(/^folder:(.+):(\d+)$/)
                  );

                  // Extract folder names for filtering
                  const folderNames = folderFiles
                    .map((folderFile) => {
                      const match = folderFile.match(/^folder:(.+):(\d+)$/);
                      return match ? match[1] : null;
                    })
                    .filter(Boolean) as string[];

                  // Create a list of files to display:
                  // 1. Include all folder entries
                  // 2. Only include individual files that are NOT part of any folder
                  const filesToDisplay = message.files.filter((fileName) => {
                    // If it's a folder entry, always include it
                    if (fileName.match(/^folder:(.+):(\d+)$/)) {
                      return true;
                    }

                    // For regular files, exclude them if they might be part of a folder
                    // This is a simple heuristic that checks if the filename contains any folder name
                    for (const folderName of folderNames) {
                      // If the file appears to be from a Google Drive folder, exclude it
                      if (fileName.includes(folderName)) {
                        return false;
                      }
                    }

                    // Include all other files (they're not part of folders)
                    return true;
                  });

                  return filesToDisplay.map((fileName, fileIndex) => {
                    // Check if the file is a folder
                    const isFolderMatch = fileName.match(/^folder:(.+):(\d+)$/);
                    if (isFolderMatch) {
                      const folderName = isFolderMatch[1];
                      const fileCount = parseInt(isFolderMatch[2], 10);

                      return (
                        <div
                          key={`${message.id}-folder-${fileIndex}`}
                          className="inline-block ml-auto bg-secondary text-secondary-foreground rounded-lg px-4 py-3 border border-border shadow-sm"
                        >
                          <div className="flex items-center gap-3">
                            <div className="flex items-center justify-center w-12 h-12 bg-accent rounded-lg">
                              <Folder className="size-6 text-accent-foreground" />
                            </div>
                            <div className="flex flex-col">
                              <span className="text-base font-medium">
                                {folderName}
                              </span>
                              <span className="text-left text-sm text-muted-foreground">
                                {fileCount} {fileCount === 1 ? "file" : "files"}
                              </span>
                            </div>
                          </div>
                        </div>
                      );
                    }

                    // Handle regular files as before
                    // Check if the file is an image
                    const isImage =
                      fileName.match(
                        /\.(jpeg|jpg|gif|png|webp|svg|heic|bmp)$/i
                      ) !== null;

                    if (
                      isImage &&
                      message.fileContents &&
                      message.fileContents[fileName]
                    ) {
                      return (
                        <div
                          key={`${message.id}-file-${fileIndex}`}
                          className="inline-block ml-auto rounded-lg overflow-hidden max-w-[320px]"
                        >
                          <div className="w-40 h-40 rounded-lg overflow-hidden">
                            <img
                              src={message.fileContents[fileName]}
                              alt={fileName}
                              className="w-full h-full object-cover"
                            />
                          </div>
                        </div>
                      );
                    }

                    // For non-image files, use the existing code
                    const { IconComponent, bgColor, label } =
                      getFileIconAndColor(fileName);

                    return (
                      <div
                        key={`${message.id}-file-${fileIndex}`}
                        className="inline-block ml-auto bg-card text-foreground rounded-lg px-4 py-3 border border-border shadow-sm"
                      >
                        <div className="flex items-center gap-3">
                          <div
                            className={`flex items-center justify-center w-12 h-12 ${bgColor} rounded-lg`}
                          >
                            <IconComponent className="size-6 text-foreground" />
                          </div>
                          <div className="flex flex-col">
                            <span className="text-base font-medium">
                              {fileName}
                            </span>
                            <span className="text-left text-sm text-muted-foreground">
                              {label}
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  });
                })()}
              </div>
            )}

            {message.role === "assistant" && message.metadata?.model_used && (
              <ResponseHeader
                model={message.metadata.model_used}
                thinkingLevel={thinkingLevel}
                onCopy={() =>
                  copyAsMarkdown(
                    message.content || "",
                    formatModelName(message.metadata!.model_used!)
                  )
                }
              />
            )}

            {message.content && (
              <motion.div
                className={`inline-block text-left rounded-lg ${
                  message.role === "user"
                    ? "bg-secondary p-3 max-w-[80%] text-secondary-foreground border border-border shadow-sm whitespace-pre-wrap"
                    : "text-foreground"
                } ${
                  state.editingMessage?.id === message.id
                    ? "w-full max-w-none"
                    : ""
                }`}
                initial={{ scale: 0.9 }}
                animate={{ scale: 1 }}
                transition={{
                  type: "spring",
                  stiffness: 500,
                  damping: 30,
                }}
              >
                {message.role === "user" ? (
                  <div>
                    {state.editingMessage?.id === message.id ? (
                      <EditQuestion
                        editingMessage={message.content}
                        handleCancel={() => handleSetEditingMessage(undefined)}
                        handleEditMessage={handleEditMessage}
                      />
                    ) : (
                      <div className="relative group">
                        <div className="text-left">{cleanContent(message.content)}</div>
                        {isLatestUserMessage(message, state.messages) &&
                          !isReplayMode && (
                            <div className="absolute -bottom-[45px] -right-[20px] opacity-0 group-hover:opacity-100 transition-opacity">
                              <Button
                                variant="ghost"
                                size="icon"
                                className="text-xs cursor-pointer hover:!bg-transparent"
                                onClick={() => {
                                  handleSetEditingMessage(message);
                                }}
                              >
                                <Pencil className="size-3 mr-1" />
                              </Button>
                            </div>
                          )}
                      </div>
                    )}
                  </div>
                ) : (
                  <MessageContent isCopilot={isCopilot}>{message.content || ''}</MessageContent>
                )}
                {message.role === "assistant" && currentSessionId && deviceId && (
                  <MessageFileAttachments
                    messageText={message.content || ""}
                    sessionId={currentSessionId}
                    deviceId={deviceId}
                    messageId={message.id}
                  />
                )}
              </motion.div>
            )}
            {message.metadata && message.metadata.model_used && (
              <motion.div
                initial={{ opacity: 0, y: -5 }}
                animate={{ opacity: 1, y: 0 }}
                className="flex items-center gap-2 mt-2 text-xs text-muted-foreground"
              >
                <div className="flex items-center gap-1.5 px-2 py-1 rounded-full bg-muted/50">
                  {message.metadata.model_used.includes("Nemotron") || 
                  message.metadata.model_used === state.toolSettings.simple_model ? (
                    <Zap className="size-3.5 text-warn" />
                  ) : (
                    <Brain className="size-3.5 text-muted-foreground/60" />
                  )}
                  <span className="font-medium">
                    {message.metadata.model_used.split('/').pop()}
                  </span>
                  {message.metadata.complexity_score !== undefined && (
                    <span className="ml-1 opacity-70">
                      ({(message.metadata.complexity_score * 100).toFixed(0)}%)
                    </span>
                  )}
                </div>
              </motion.div>
            )}

            {message.plan && (
              <motion.div
                className="mt-2"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
              >
                <PlanDisplay 
                  plan={message.plan} 
                  isCollapsed={collapsedPlans.has(message.id)}
                  onToggle={() => togglePlanCollapse(message.id)}
                />
              </motion.div>
            )}

            {message.action && (
              <motion.div
                className="mt-2"
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.1 * index, duration: 0.3 }}
              >
                <Action
                  workspaceInfo={state.workspaceInfo}
                  type={message.action.type}
                  value={message.action.data}
                  onClick={() => handleClickAction(message.action, true)}
                />
              </motion.div>
            )}
          </motion.div>
          </div>
          );
        })}

        {/* Debug: log thinking messages count on every render */}
        {/* Debug: console.log("[thinking]", state.thinkingMessages.length, state.isLoading) */}

        {state.isLoading && (
          <div>
            {/* Live thinking indicator while loading */}
            {state.thinkingMessages.length > 0 && (
              <InlineThinkingBlock messages={state.thinkingMessages} />
            )}
            <motion.div
              className="mb-4 text-left"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{
                type: "spring",
                stiffness: 300,
                damping: 30,
              }}
            >
              <motion.div
                className="inline-block p-3 text-left rounded-lg bg-secondary border border-border text-muted-foreground"
                initial={{ scale: 0.95 }}
                animate={{ scale: 1 }}
                transition={{
                  type: "spring",
                  stiffness: 400,
                  damping: 25,
                }}
              >
                <div className="flex items-center gap-3">
                  <Brain className="size-3.5 text-muted-foreground/60" />
                  <div className="flex space-x-2">
                  <div className="w-2 h-2 bg-foreground rounded-full animate-[dot-bounce_1.2s_ease-in-out_infinite_0ms]" />
                  <div className="w-2 h-2 bg-foreground rounded-full animate-[dot-bounce_1.2s_ease-in-out_infinite_200ms]" />
                  <div className="w-2 h-2 bg-foreground rounded-full animate-[dot-bounce_1.2s_ease-in-out_infinite_400ms]" />
                  </div>
                </div>
              </motion.div>
            </motion.div>
          </div>
        )}

        
        {state.isCompleted && (
          <div className="flex gap-x-2 items-center bg-[#25BA3B1E] text-success text-sm p-2 rounded-full">
            <Check className="size-4" />
            <span>{brandingConfig.messages.taskCompleted}</span>
          </div>
        )}

        {state.isStopped && (
          <div className="flex gap-x-2 items-center bg-[#ffbf361f] text-warn text-sm p-2 rounded-full">
            <CircleStop className="size-4" />
            <span>{brandingConfig.messages.taskStopped}</span>
          </div>
        )}

        <div ref={messagesEndRef} />
      </motion.div>
      <motion.div
        className="sticky bottom-0 left-0 w-full"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.2, duration: 0.3 }}
      >
        <QuestionInput
          hideSettings
          className="p-4 pb-0 w-full max-w-none"
          textareaClassName="h-30 w-full"
          placeholder="Ask me anything..."
          value={state.currentQuestion}
          setValue={setCurrentQuestion}
          handleKeyDown={handleKeyDown}
          handleSubmit={handleQuestionSubmit}
          handleEnhancePrompt={handleEnhancePrompt}
          handleCancel={handleCancel}
          socket={socket}
        />
      </motion.div>
    </div>
  );
};

export default ChatMessage;