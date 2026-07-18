"use client"

import { useEffect, useRef } from "react"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { cn } from "@/lib/utils"

export interface ChartProps {
  title: string
  description?: string
  data: Array<{ x: string | number; y: number }> | Array<Record<string, any>>
  type?: "line" | "bar" | "area" | "pie" | "radar"
  xAxisKey?: string
  yAxisKey?: string
  theme?: string
  seriesNames?: string[]
  showGrid?: boolean
  showLegend?: boolean
  useGradient?: boolean
  subtext?: string
  className?: string
}

/**
 * Chart - Renders JSON data as a chart preview
 *
 * Display-only component for visualizing data
 */
export function Chart({ 
  title, 
  description, 
  data, 
  type = "line", 
  xAxisKey = "x",
  yAxisKey = "y",
  theme = "default",
  seriesNames,
  showGrid = true,
  showLegend = false,
  useGradient = false,
  subtext,
  className 
}: ChartProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  // Ensure data is an array — LLMs sometimes send objects or strings
  const safeData = Array.isArray(data) ? data : typeof data === 'object' && data !== null ? Object.values(data) : [];

  // Transform data to expected format
  const transformedData = safeData.map((item: any) => {
    let x = item[xAxisKey] ?? item.x ?? item.name ?? item.date ?? item.label ?? item.category;
    let y = item[yAxisKey] ?? item.y ?? item.value ?? item.amount ?? item.score ?? 0;
    
    if (typeof y === 'string') {
      y = parseFloat(y.replace(/[^0-9.-]/g, ''));
    }
    
    return { x, y: Number(y) };
  });

  // Define color schemes
  const getColors = (theme: string) => {
    switch (theme) {
      case "corporate":
        return ["#3b82f6", "#1d4ed8", "#60a5fa", "#93c5fd"];
      case "sunset":
        return ["#f59e0b", "#dc2626", "#7c3aed", "#ec4899"];
      case "vibrant":
        return ["#8b5cf6", "#ec4899", "#3b82f6", "#10b981", "#f59e0b"];
      case "ocean":
        return ["#06b6d4", "#0891b2", "#0e7490", "#155e75"];
      default:
        return ["#3b82f6", "#8b5cf6", "#ec4899", "#10b981", "#f59e0b", "#ef4444"];
    }
  };

  useEffect(() => {
    if (!canvasRef.current || !transformedData.length) return

    const canvas = canvasRef.current
    const ctx = canvas.getContext("2d")
    if (!ctx) return

    // Set canvas size for better resolution
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * 2;
    canvas.height = rect.height * 2;
    ctx.scale(2, 2);

    // Clear canvas
    ctx.clearRect(0, 0, rect.width, rect.height)

    // Set dimensions
    const width = rect.width
    const height = rect.height
    const colors = getColors(theme);

    if (type === "pie") {
      // Pie chart rendering
      const centerX = width / 2;
      const centerY = height / 2;
      const radius = Math.min(width, height) * 0.35;
      
      // Calculate total
      const total = transformedData.reduce((sum, d) => sum + Math.abs(d.y), 0);
      
      // Draw pie slices
      let currentAngle = -Math.PI / 2; // Start at top
      
      transformedData.forEach((point, i) => {
        const sliceAngle = (Math.abs(point.y) / total) * 2 * Math.PI;
        
        // Draw slice
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.arc(centerX, centerY, radius, currentAngle, currentAngle + sliceAngle);
        ctx.closePath();
        ctx.fillStyle = colors[i % colors.length];
        ctx.fill();
        
        // Draw border
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.stroke();
        
        // Draw label if slice is big enough
        if (sliceAngle > 0.3) {
          const labelAngle = currentAngle + sliceAngle / 2;
          const labelX = centerX + Math.cos(labelAngle) * (radius * 0.7);
          const labelY = centerY + Math.sin(labelAngle) * (radius * 0.7);
          
          ctx.fillStyle = "#ffffff";
          ctx.font = "12px sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          
          const percentage = ((Math.abs(point.y) / total) * 100).toFixed(1);
          ctx.fillText(`${percentage}%`, labelX, labelY);
        }
        
        currentAngle += sliceAngle;
      });
      
      // Draw legend if enabled
      if (showLegend) {
        const legendX = 20;
        let legendY = height - (transformedData.length * 20 + 10);
        
        ctx.font = "11px sans-serif";
        
        transformedData.forEach((point, i) => {
          // Color box
          ctx.fillStyle = colors[i % colors.length];
          ctx.fillRect(legendX, legendY, 12, 12);
          
          // Label
          ctx.fillStyle = "#6b7280";
          ctx.textAlign = "left";
          ctx.fillText(
            `${point.x}: $${point.y.toLocaleString()}`, 
            legendX + 18, 
            legendY + 10
          );
          
          legendY += 18;
        });
      }
      
    } else if (type === "radar") {
      // Radar chart rendering
      const centerX = width / 2;
      const centerY = height / 2;
      const radius = Math.min(width, height) * 0.35;
      const angleStep = (2 * Math.PI) / transformedData.length;
      
      // Find max value for scaling
      const maxValue = Math.max(...transformedData.map(d => d.y));
      const levels = 5;
      
      // Draw grid circles
      ctx.strokeStyle = "#e5e7eb";
      ctx.lineWidth = 1;
      
      for (let i = 1; i <= levels; i++) {
        const levelRadius = (radius / levels) * i;
        ctx.beginPath();
        ctx.arc(centerX, centerY, levelRadius, 0, 2 * Math.PI);
        ctx.stroke();
        
        // Draw level labels
        ctx.fillStyle = "#9ca3af";
        ctx.font = "10px sans-serif";
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        const levelValue = (maxValue / levels) * i;
        ctx.fillText(levelValue.toFixed(0), centerX - levelRadius - 5, centerY);
      }
      
      // Draw axes
      transformedData.forEach((_, i) => {
        const angle = i * angleStep - Math.PI / 2;
        const x = centerX + Math.cos(angle) * radius;
        const y = centerY + Math.sin(angle) * radius;
        
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(x, y);
        ctx.strokeStyle = "#e5e7eb";
        ctx.lineWidth = 1;
        ctx.stroke();
      });
      
      // Draw data
      ctx.beginPath();
      transformedData.forEach((point, i) => {
        const angle = i * angleStep - Math.PI / 2;
        const value = (point.y / maxValue) * radius;
        const x = centerX + Math.cos(angle) * value;
        const y = centerY + Math.sin(angle) * value;
        
        if (i === 0) {
          ctx.moveTo(x, y);
        } else {
          ctx.lineTo(x, y);
        }
      });
      ctx.closePath();
      
      // Fill area
      if (useGradient) {
        const gradient = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, radius);
        gradient.addColorStop(0, colors[0] + "40");
        gradient.addColorStop(1, colors[0] + "10");
        ctx.fillStyle = gradient;
      } else {
        ctx.fillStyle = colors[0] + "30";
      }
      ctx.fill();
      
      // Draw border
      ctx.strokeStyle = colors[0];
      ctx.lineWidth = 2;
      ctx.stroke();
      
      // Draw points
      transformedData.forEach((point, i) => {
        const angle = i * angleStep - Math.PI / 2;
        const value = (point.y / maxValue) * radius;
        const x = centerX + Math.cos(angle) * value;
        const y = centerY + Math.sin(angle) * value;
        
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, 2 * Math.PI);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.strokeStyle = colors[0];
        ctx.lineWidth = 2;
        ctx.stroke();
      });
      
      // Draw labels
      ctx.fillStyle = "#374151";
      ctx.font = "12px sans-serif";
      transformedData.forEach((point, i) => {
        const angle = i * angleStep - Math.PI / 2;
        const labelRadius = radius + 20;
        const x = centerX + Math.cos(angle) * labelRadius;
        const y = centerY + Math.sin(angle) * labelRadius;
        
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        
        // Adjust text alignment based on position
        if (Math.abs(x - centerX) < 10) {
          ctx.textAlign = "center";
        } else if (x < centerX) {
          ctx.textAlign = "right";
        } else {
          ctx.textAlign = "left";
        }
        
        ctx.fillText(String(point.x), x, y);
      });
      
    } else {
      // Line, bar, and area charts
      const padding = 50;
      const rightPadding = 20;
      const bottomPadding = 40;

      // Find min/max values
      const yValues = transformedData.map((d) => d.y);
      const minY = type === "bar" ? 0 : Math.min(0, ...yValues);
      const maxY = Math.max(...yValues);

      // Add padding to Y values
      const yRange = maxY - minY || 1;
      const yPadding = yRange * 0.1;
      const adjustedMinY = minY - (minY < 0 ? yPadding : 0);
      const adjustedMaxY = maxY + yPadding;

      // Scale functions
      const scaleX = (index: number) => {
        const chartWidth = width - padding - rightPadding;
        if (type === "bar") {
          return padding + (index + 0.5) * (chartWidth / transformedData.length);
        }
        return padding + (index * chartWidth) / (transformedData.length - 1 || 1);
      };
      
      const scaleY = (y: number) => {
        const chartHeight = height - padding - bottomPadding;
        return height - bottomPadding - ((y - adjustedMinY) * chartHeight) / (adjustedMaxY - adjustedMinY || 1);
      };

      // Draw axes
      ctx.beginPath();
      ctx.strokeStyle = "#e5e7eb";
      ctx.lineWidth = 1;
      
      // Y-axis
      ctx.moveTo(padding, padding);
      ctx.lineTo(padding, height - bottomPadding);
      
      // X-axis
      ctx.moveTo(padding, height - bottomPadding);
      ctx.lineTo(width - rightPadding, height - bottomPadding);
      ctx.stroke();

      // Draw grid lines if enabled
      if (showGrid) {
        ctx.strokeStyle = "#f3f4f6";
        ctx.lineWidth = 0.5;
        
        // Horizontal grid lines
        for (let i = 1; i < 5; i++) {
          const y = padding + (i * (height - padding - bottomPadding)) / 5;
          ctx.beginPath();
          ctx.moveTo(padding, y);
          ctx.lineTo(width - rightPadding, y);
          ctx.stroke();
        }
        
        // Vertical grid lines for bar chart
        if (type === "bar") {
          transformedData.forEach((_, i) => {
            const x = scaleX(i);
            ctx.beginPath();
            ctx.moveTo(x, padding);
            ctx.lineTo(x, height - bottomPadding);
            ctx.stroke();
          });
        }
      }

      // Set color
      const primaryColor = colors[0];

      // Draw data based on type
      if (type === "area") {
        // Draw area fill
        ctx.beginPath();
        ctx.moveTo(scaleX(0), scaleY(0));
        
        transformedData.forEach((point, i) => {
          ctx.lineTo(scaleX(i), scaleY(point.y));
        });
        
        ctx.lineTo(scaleX(transformedData.length - 1), scaleY(0));
        ctx.closePath();
        
        if (useGradient) {
          const gradient = ctx.createLinearGradient(0, padding, 0, height - bottomPadding);
          gradient.addColorStop(0, primaryColor + "40");
          gradient.addColorStop(1, primaryColor + "10");
          ctx.fillStyle = gradient;
        } else {
          ctx.fillStyle = primaryColor + "30";
        }
        ctx.fill();
        
        // Draw line on top
        ctx.beginPath();
        ctx.strokeStyle = primaryColor;
        ctx.lineWidth = 2;
        
        transformedData.forEach((point, i) => {
          const x = scaleX(i);
          const y = scaleY(point.y);
          
          if (i === 0) {
            ctx.moveTo(x, y);
          } else {
            ctx.lineTo(x, y);
          }
        });
        ctx.stroke();
        
      } else if (type === "line") {
        // Draw line
        ctx.beginPath();
        ctx.strokeStyle = primaryColor;
        ctx.lineWidth = 2;

        transformedData.forEach((point, i) => {
          const x = scaleX(i);
          const y = scaleY(point.y);

          if (i === 0) {
            ctx.moveTo(x, y);
          } else {
            ctx.lineTo(x, y);
          }
        });
        ctx.stroke();

        // Draw points
        transformedData.forEach((point, i) => {
          const x = scaleX(i);
          const y = scaleY(point.y);
          
          ctx.beginPath();
          ctx.fillStyle = "#ffffff";
          ctx.strokeStyle = primaryColor;
          ctx.lineWidth = 2;
          ctx.arc(x, y, 4, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        });
        
      } else if (type === "bar") {
        const totalBarWidth = (width - padding - rightPadding) / transformedData.length;
        const barWidth = totalBarWidth * 0.6;
        const barGap = totalBarWidth * 0.4;

        transformedData.forEach((point, i) => {
          const x = padding + (i * totalBarWidth) + (barGap / 2);
          const y = scaleY(point.y);
          const zeroY = scaleY(0);
          const barHeight = zeroY - y;

          // Draw bar with gradient
          if (useGradient) {
            const gradient = ctx.createLinearGradient(x, y, x, zeroY);
            gradient.addColorStop(0, colors[i % colors.length]);
            gradient.addColorStop(1, colors[i % colors.length] + "80");
            ctx.fillStyle = gradient;
          } else {
            ctx.fillStyle = colors[i % colors.length];
          }
          
          ctx.fillRect(x, Math.min(y, zeroY), barWidth, Math.abs(barHeight));
          
          // Draw value on top of bar
          ctx.fillStyle = "#374151";
          ctx.font = "11px sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = y < zeroY ? "bottom" : "top";
          const valueText = point.y >= 1000 ? `${(point.y / 1000).toFixed(1)}k` : point.y.toFixed(0);
          ctx.fillText(valueText, x + barWidth / 2, y - 5);
        });
      }

      // Draw labels
      ctx.fillStyle = "#6b7280";
      ctx.font = "11px sans-serif";

      // X-axis labels
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      transformedData.forEach((point, i) => {
        const x = scaleX(i);
        
        // Rotate labels if they're long
        if (String(point.x).length > 8) {
          ctx.save();
          ctx.translate(x, height - bottomPadding + 5);
          ctx.rotate(-Math.PI / 4);
          ctx.textAlign = "right";
          ctx.textBaseline = "middle";
          ctx.fillText(String(point.x), 0, 0);
          ctx.restore();
        } else {
          ctx.fillText(String(point.x), x, height - bottomPadding + 5);
        }
      });

      // Y-axis labels
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      const yLabelCount = 5;
      for (let i = 0; i <= yLabelCount; i++) {
        const value = adjustedMinY + (i * (adjustedMaxY - adjustedMinY)) / yLabelCount;
        const y = scaleY(value);
        
        let label: string;
        if (Math.abs(value) >= 1000) {
          label = `$${(value / 1000).toFixed(1)}k`;
        } else {
          label = `$${value.toFixed(value % 1 === 0 ? 0 : 2)}`;
        }
        
        ctx.fillText(label, padding - 5, y);
      }

      // Draw legend if enabled
      if (showLegend && seriesNames && seriesNames.length > 0) {
        ctx.font = "12px sans-serif";
        ctx.fillStyle = primaryColor;
        ctx.textAlign = "left";
        
        const legendX = padding;
        const legendY = 20;
        
        // Draw legend marker
        ctx.fillRect(legendX, legendY - 5, 15, 3);
        
        // Draw legend text
        ctx.fillStyle = "#6b7280";
        ctx.fillText(seriesNames[0], legendX + 20, legendY);
      }
    }

  }, [transformedData, type, xAxisKey, yAxisKey, theme, showGrid, showLegend, seriesNames, useGradient])

  if (!data || data.length === 0) {
    return (
      <Card className={cn("overflow-hidden", className)}>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </CardHeader>
        <CardContent>
          <div className="w-full aspect-[2/1] flex items-center justify-center text-muted-foreground">
            No data available
          </div>
        </CardContent>
      </Card>
    )
  }

  return (
    <Card className={cn("overflow-hidden", className)}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
        {subtext && <CardDescription className="text-xs">{subtext}</CardDescription>}
      </CardHeader>
      <CardContent>
        <div className="w-full aspect-[2/1] relative">
          <canvas 
            ref={canvasRef} 
            className="w-full h-full"
            style={{ width: '100%', height: '100%' }}
          />
        </div>
      </CardContent>
    </Card>
  )
}