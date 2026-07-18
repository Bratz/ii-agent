// components/agent-renderer.tsx
import React, { useEffect, useState } from 'react';
import { subscribe, getTool } from '../agentic-ui/ag-ui-client';
import { FallbackComponent } from '@/components/fallback-component';

interface RenderedComponent {
  id: string;
  componentName: string;
  props: Record<string, unknown>;
}

export function AgentRenderer({ children }: { children?: React.ReactNode }) {
  const [renderedComponents, setRenderedComponents] = useState<RenderedComponent[]>([]);

  // Add this debug effect
  useEffect(() => {
    console.log('🚀 AgentRenderer mounted!');
    console.log('Initial renderedComponents:', renderedComponents);
    
    return () => {
      console.log('🔥 AgentRenderer unmounting');
    };
  }, []);

  useEffect(() => {
    console.log('📊 Setting up AgentRenderer listeners...');
    
    // 1. Subscribe to AG-UI client events
    const unsubscribe = subscribe((event) => {
      console.log('🎯 AG-UI Client Event in AgentRenderer:', event);
      
      if (event.type === 'renderComponent') {
        const { componentName, props } = event.payload;
        console.log('➕ Adding component:', componentName);
        setRenderedComponents(prev => {
          const newComponents = [...prev, {
            id: `${componentName}-${Date.now()}`,
            componentName,
            props
          }];
          console.log('📦 New components state:', newComponents);
          return newComponents;
        });
      }
    });

    // 2. Listen for custom DOM events
    const handleAGUIEvent = (event: CustomEvent) => {
      console.log('🌟 AG-UI DOM Event in AgentRenderer:', event.detail);
      
      const { type, payload } = event.detail;
      
      if (type === 'renderComponent') {
        const { componentName, props } = payload;
        console.log('➕ Adding component from DOM event:', componentName);
        setRenderedComponents(prev => {
          const newComponents = [...prev, {
            id: `${componentName}-${Date.now()}`,
            componentName,
            props
          }];
          console.log('📦 New components state from DOM:', newComponents);
          return newComponents;
        });
      }
    };
    
    window.addEventListener('ag-ui-event', handleAGUIEvent as EventListener);
    console.log('✅ Event listeners attached');

    // Cleanup
    return () => {
      console.log('🧹 Cleaning up AgentRenderer listeners');
      unsubscribe();
      window.removeEventListener('ag-ui-event', handleAGUIEvent as EventListener);
    };
  }, []);

  // Log when components change
  useEffect(() => {
    console.log('🔄 renderedComponents updated:', renderedComponents);
  }, [renderedComponents]);

  console.log('🎨 AgentRenderer rendering with', renderedComponents.length, 'components');

  return (
    <div className="agent-renderer" data-testid="agent-renderer">
      {children}
      <div className="agent-components space-y-4" data-components-count={renderedComponents.length}>
        {renderedComponents.length === 0 && (
          <div className="text-muted-foreground text-sm p-4 border border-dashed border-white/[0.06] rounded">
            No AG-UI components rendered yet
          </div>
        )}
        {renderedComponents.map((item) => {
          const Component = getTool(item.componentName);
          console.log('🔍 Looking for component:', item.componentName, '→', !!Component);
          
          if (!Component) {
            return (
              <FallbackComponent
                key={item.id}
                componentType={item.componentName}
                props={item.props}
                error={`Component "${item.componentName}" not found in registry`}
              />
            );
          }
          
          return <Component key={item.id} {...item.props} />;
        })}
      </div>
    </div>
  );
}